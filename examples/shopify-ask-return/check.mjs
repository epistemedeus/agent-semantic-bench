// One saved, single-turn Shopify Ask exchange. Pure functions, no I/O.
import { isDeepStrictEqual as same } from 'node:util';

const object = x => x !== null && typeof x === 'object' && !Array.isArray(x);
const text = x => typeof x === 'string' && x.trim().length > 0;
const id = x => text(x) || Number.isSafeInteger(x);
const capability = 'dev.ucp.common.ask';
const service = 'dev.ucp.common';
const versions = ['draft', '2026-08-25'];
const contextFields = ['address_country', 'address_region', 'language', 'currency', 'intent'];
const unavailable = 'I can’t confirm this return. Please check with the store before sending the item back.';

function https(value, origin) {
  if (!text(value)) return false;
  try {
    const u = new URL(value);
    return u.protocol === 'https:' && !u.username && !u.password && !u.hash &&
      u.href === value && (!origin || u.origin === origin);
  } catch { return false; }
}

function askProblem(ask) {
  if (!object(ask) || Object.keys(ask).some(k => !['query', 'context', 'ids'].includes(k)))
    return 'use_query_context_ids_only';
  if (!text(ask.query) || Array.from(ask.query).length > 10000) return 'invalid_query';
  if ('context' in ask && (!object(ask.context) ||
      Object.entries(ask.context).some(([k,v]) => !contextFields.includes(k) || !text(v)) ||
      Buffer.byteLength(JSON.stringify(ask.context)) > 8192)) return 'invalid_context';
  if ('ids' in ask && (!Array.isArray(ask.ids) || ask.ids.length > 10 ||
      ask.ids.some(x => !text(x) || !/^gid:\/\/shopify\/(Product|ProductVariant|Collection)\/[1-9]\d*$/.test(x))))
    return 'invalid_catalog_ids';
}

// Construct only the discovery request until the saved list has been checked.
export function listRequest(profile, requestId = 1) {
  if (!https(profile) || !id(requestId)) throw new TypeError('invalid_profile_or_id');
  return { jsonrpc:'2.0', method:'tools/list', id:requestId,
    params:{ arguments:{ meta:{ 'ucp-agent':{ profile } } } } };
}

function profileProblem(c) {
  if (!text(c.store) || !https(c.store + '/', c.store)) return 'invalid_store_origin';
  if (!https(c.profile)) return 'invalid_agent_url';
  const v = c.agent?.ucp?.version;
  if (!versions.includes(v)) return 'unsupported_agent_version';
  for (const key of ['agent', 'business']) {
    const ucp = c[key]?.ucp;
    if (ucp?.version !== v) return key + '_version_mismatch';
    const caps = ucp.capabilities?.[capability];
    if (!Array.isArray(caps) || !caps.some(x => x?.version === v)) return key + '_missing_ask';
    const bindings = ucp.services?.[service];
    if (!Array.isArray(bindings) || !bindings.some(b => b?.version === v && b.transport === 'mcp' &&
      (key === 'agent' || b.endpoint === c.store + '/api/ucp/mcp'))) return key + '_common_mcp_missing';
  }
}

function exchangeProblem(x, store, expected) {
  if (x?.url !== store + '/api/ucp/mcp' || x.method !== 'POST') return 'wrong_route';
  const req = x.request;
  if (!id(req?.id) || !same(req, expected)) return 'request_mismatch';
  if (x.status === 429) return 'http_429_wait_retry_after';
  if (x.status !== 200) return 'http_failure';
  const r = x.reply;
  if (!object(r) || r.jsonrpc !== '2.0' || r.id !== req.id) return 'reply_mismatch';
  if ('error' in r) return 'rpc_error';
  if (!object(r.result)) return 'missing_result';
  if ('isError' in r.result && r.result.isError !== false) return 'tool_error';
}

function discoveryProblem(c) {
  const problem = profileProblem(c);
  if (problem) return problem;
  const reqId = c.list?.request?.id;
  if (!id(reqId)) return 'missing_list_request';
  const invalid = exchangeProblem(c.list, c.store, listRequest(c.profile, reqId));
  if (invalid) return invalid;
  const { tools, nextCursor } = c.list.reply.result;
  if (!Array.isArray(tools)) return 'missing_tools';
  const matches = tools.filter(t => t?.name === 'ask_business');
  if (!matches.length) return nextCursor ? 'more_tools_pages' : 'ask_not_listed';
  if (matches.length !== 1 || matches[0].inputSchema?.type !== 'object') return 'invalid_tool_listing';
}

export function callRequest(c, requestId = 2) {
  const problem = discoveryProblem(c) || askProblem(c.expected?.ask);
  if (problem) throw new TypeError(problem);
  if (!id(requestId) || requestId === c.list.request.id) throw new TypeError('use_distinct_ids');
  const r = listRequest(c.profile, requestId);
  r.method = 'tools/call';
  r.params.name = 'ask_business';
  r.params.arguments.ask = structuredClone(c.expected.ask);
  return r;
}

function messageProblem(sc) {
  if (!('messages' in sc)) return;
  if (!Array.isArray(sc.messages)) return 'malformed_messages';
  const codes = sc.messages.map(m => m?.code);
  for (const code of ['ask_rate_limited', 'ask_unavailable', 'invalid_input',
    'unsupported_id', 'id_limit_exceeded', 'not_found']) {
    if (codes.includes(code)) return code;
  }
  if (codes.length) return 'review_messages';
}

function responseProblem(sc, version) {
  if (!object(sc)) return 'missing_structured_content';
  const problem = messageProblem(sc);
  if (problem) return problem;
  if (sc.ucp?.version !== version) return 'response_version_mismatch';
  if ('status' in sc.ucp && sc.ucp.status !== 'success') return 'ucp_failure';
  if ('capabilities' in sc.ucp) {
    const caps = sc.ucp.capabilities?.[capability];
    if (!Array.isArray(caps) || !caps.some(x => x?.version === version)) return 'ask_not_negotiated';
  }
  if (!object(sc.answer) || !text(sc.answer.plain)) return 'missing_plain_answer';
}

function citation(links, expected) {
  if (!Array.isArray(links)) return 'missing_links';
  const policies = links.filter(l => l?.type === 'refund_policy');
  if (!policies.length) return 'missing_refund_policy';
  if (policies.length !== 1) return 'ambiguous_refund_policy';
  const p = policies[0];
  if ('id' in p || p.url !== expected) return 'wrong_refund_policy';
}

// Keep the trusted expectation independent of both the saved response and UI.
// Strict equality catches reversed meaning, extra promises and hedged answers.
export function project(c) {
  const stages = { discovery:'skip', rpc:'skip', response:'skip', condition:'skip', source:'skip' };
  function hold(reason) {
    return { stages, reason, buyer:{ answer:unavailable, source:null } };
  }
  if (!object(c)) return hold('invalid_case');
  stages.discovery = 'fail';
  const bad = discoveryProblem(c);
  if (bad) return hold(bad);
  stages.discovery = 'pass';
  const e = c.expected;
  const issue = askProblem(e?.ask);
  if (issue) return hold(issue);
  if (!text(e.answer) || !text(e.condition) || !e.answer.includes(e.condition) ||
      !https(e.source, c.store)) return hold('invalid_expectation');
  stages.rpc = 'fail';
  const callId = c.call?.request?.id;
  if (!id(callId) || callId === c.list.request.id) return hold('use_distinct_ids');
  const mismatch = exchangeProblem(c.call, c.store, callRequest(c, callId));
  if (mismatch) return hold(mismatch);
  stages.rpc = 'pass';
  stages.response = 'fail';
  const sc = c.call.reply.result.structuredContent;
  const problem = responseProblem(sc, c.agent.ucp.version);
  if (problem) return hold(problem);
  stages.response = 'pass';
  const plain = sc.answer.plain;
  const sourceProblem = citation(sc.links, e.source);
  stages.condition = plain === e.answer ? 'pass' : 'fail';
  stages.source = sourceProblem ? 'fail' : 'pass';
  if (!plain.includes(e.condition)) return hold('condition_missing');
  if (plain !== e.answer) return hold('answer_changed');
  if (sourceProblem) return hold(sourceProblem);
  return { stages, reason:null, buyer:{ answer:plain, source:e.source } };
}

// A parsed candidate alone cannot demonstrate what the shopper received.
export function check(c) {
  const { stages, reason, buyer } = project(c);
  stages.render = 'skip';
  if (reason) return { ok:false, stages, reason, buyer };
  if (!same(c.rendered, buyer)) {
    stages.render = 'fail';
    const reason = c.rendered?.answer !== buyer.answer ? 'buyer_answer_mismatch'
      : c.rendered.source !== buyer.source ? 'buyer_source_mismatch' : 'unexpected_buyer_fields';
    return { ok:false, stages, reason, buyer:{ answer:unavailable, source:null } };
  }
  stages.render = 'pass';
  return { ok:true, stages, reason:null, buyer };
}
