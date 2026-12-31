import { test } from 'node:test';
import assert from 'node:assert/strict';
import { callRequest, check, listRequest, project } from './check.mjs';
import { scenario, jacket, reference } from './examples.mjs';
import { mockAsk } from './ucp-mcp-adapter.mjs';
import saved from './shopify.json' with { type:'json' };

test('published request objects and response excerpt', () => {
  const c = reference();
  assert.deepEqual(c.list.request, saved.list);
  assert.deepEqual(c.call.request, saved.call);
  assert.deepEqual(c.call.reply.result.structuredContent, saved.structuredContent);
  const report = check(c);
  assert.equal(report.ok, true);
  assert.equal(report.buyer.source, saved.structuredContent.links[1].url);
  assert.equal(report.buyer.answer, saved.structuredContent.answer.plain);
  assert.equal(Object.values(report.stages).every(x => x === 'pass'), true);
});

test('two distinct request IDs, matching reply IDs and client profile', () => {
  const c = jacket();
  c.list.request = listRequest(c.profile, 'list');
  c.list.reply.id = 'list';
  c.call.request = callRequest(c, 'answer');
  c.call.reply.id = 'answer';
  assert.equal(check(c).ok, true);
});

test('dated version, synthetic profile and explicit success', () => {
  const c = JSON.parse(JSON.stringify(jacket()).replaceAll('draft','2026-08-25').replaceAll(
    'https://shopify.dev/ucp/agent-profiles/examples/2026-08-25/ask.json','https://agent.example/profile.json'));
  const { ucp } = c.call.reply.result.structuredContent;
  ucp.status = 'success';
  ucp.capabilities = { 'dev.ucp.common.ask':[{version:'2026-08-25'}] };
  assert.equal(check(c).ok, true);
});

test('no outbound call can be built for the unlisted fixture', () => {
  const c = scenario('unlisted');
  assert.throws(() => callRequest(c), /ask_not_listed/);
  assert.equal(check(c).stages.rpc, 'skip');
});

test('unavailable text with a recoverable error differs from an ambiguous success', () => {
  const down = check(scenario('unavailable'));
  const vague = check(scenario('ambiguous'));
  assert.deepEqual([down.stages.rpc, down.stages.response, down.stages.condition], ['pass','fail','skip']);
  assert.deepEqual([vague.stages.rpc, vague.stages.response, vague.stages.condition], ['pass','pass','fail']);
  assert.deepEqual(down.buyer, vague.buyer);
});

test('eligibility cannot be rescued by the text mirror or a legacy answer', () => {
  const c = jacket();
  const result = c.call.reply.result;
  result.structuredContent = {ucp:{version:'draft'},answer:c.expected.answer,sources:[{url:c.expected.source}]};
  assert.equal(check(c).reason, 'missing_plain_answer');
  delete result.structuredContent;
  assert.equal(check(c).reason, 'missing_structured_content');
});

test('same record recovers after unavailable, citation loss and UI truncation', () => {
  const c = jacket();
  const sc = c.call.reply.result.structuredContent;
  sc.messages = [{ code:'ask_unavailable', type:'error', severity:'recoverable', content:'Try later.' }];
  const links = sc.links;
  delete sc.links;
  assert.equal(check(c).reason, 'ask_unavailable');
  delete sc.messages;
  assert.equal(check(c).reason, 'missing_links');
  sc.links = links;
  c.rendered.answer = 'No.';
  assert.equal(check(c).reason, 'buyer_answer_mismatch');
  c.rendered = project(c).buyer;
  assert.equal(check(c).ok, true);
});

test('independent expectation: a misleading answer copied into the UI still fails', () => {
  const c = scenario('contradiction');
  c.rendered.answer = c.call.reply.result.structuredContent.answer.plain;
  assert.equal(check(c).reason, 'answer_changed');
});

test('mock rejects an old call, changed question or missing metadata', () => {
  const c = jacket();
  const mock = mockAsk({profile:c.profile, ask:c.expected.ask, structuredContent:{}});
  const req = structuredClone(c.call.request);
  req.params.name = 'search_shop_policies_and_faqs';
  assert.equal(mock(req).error.code, -32602);
  req.params.name = 'ask_business';
  req.params.arguments.ask.query = 'different';
  assert.equal(mock(req).error.code, -32602);
  delete req.params.arguments.meta;
  assert.equal(mock(req).error.code, -32602);
});

const cases = [
  ['old version','unsupported_agent_version', c => c.agent.ucp.version = '2026-04-08'],
  ['no capability','agent_missing_ask', c => c.agent.ucp.capabilities = {}],
  ['no store capability','business_missing_ask', c => c.business.ucp.capabilities = {}],
  ['bad binding','business_common_mcp_missing', c => c.business.ucp.services['dev.ucp.common'][0].endpoint += '/other'],
  ['old route','wrong_route', c => c.call.url = c.store + '/api/mcp'],
  ['old route on list','wrong_route', c => c.list.url = c.store + '/api/mcp'],
  ['list without profile','request_mismatch', c => delete c.list.request.params.arguments.meta],
  ['profile drift','request_mismatch', c => c.call.request.params.arguments.meta['ucp-agent'].profile += 'x'],
  ['unexpected old arguments','request_mismatch', c => c.call.request.params.arguments.query = 'extra'],
  ['wrong request','request_mismatch', c => c.call.request.params.arguments.ask.query = 'different'],
  ['duplicated ID','use_distinct_ids', c => c.call.request.id = c.list.request.id],
  ['wrong call reply ID','reply_mismatch', c => c.call.reply.id = '2'],
  ['wrong list reply ID','reply_mismatch', c => c.list.reply.id = 200],
  ['list RPC error','rpc_error', c => c.list.reply.error = {code:-32602}],
  ['more pages','more_tools_pages', c => c.list.reply.result = {tools:[], nextCursor:'next'}],
  ['invalid listing','invalid_tool_listing', c => delete c.list.reply.result.tools[0].inputSchema],
  ['HTTP 429','http_429_wait_retry_after', c => c.call.status = 429],
  ['HTTP failure','http_failure', c => c.call.status = 503],
  ['tool error','tool_error', c => c.call.reply.result.isError = true],
  ['RPC error','rpc_error', c => c.call.reply.error = {code:-32602}],
  ['version drift','response_version_mismatch', (c,s) => s.ucp.version = '2026-01'],
  ['explicit UCP error','ucp_failure', (c,s) => s.ucp.status = 'error'],
  ['inactive Ask','ask_not_negotiated', (c,s) => s.ucp.capabilities = {}],
  ['malformed messages','malformed_messages', (c,s) => s.messages = {}],
  ['unknown message','review_messages', (c,s) => s.messages = [{code:'other'}]],
  ['empty answer','missing_plain_answer', (c,s) => s.answer.plain = ' '],
  ['no citation','missing_links', (c,s) => delete s.links],
  ['FAQ instead','missing_refund_policy', (c,s) => s.links[0].type = 'product'],
  ['wrong site','wrong_refund_policy', (c,s) => s.links[0].url = 'https://wrong.example/refund'],
  ['wrong path','wrong_refund_policy', (c,s) => s.links[0].url = c.store + '/products/jacket'],
  ['policy with ID','wrong_refund_policy', (c,s) => s.links[0].id = '123'],
  ['multiple citations','ambiguous_refund_policy', (c,s) => s.links.push({...s.links[0]})],
  ['foreign expectation','invalid_expectation', c => c.expected.source = 'https://wrong.example/refund'],
  ['no rendered result','buyer_answer_mismatch', c => delete c.rendered],
  ['source dropped by UI','buyer_source_mismatch', c => delete c.rendered.source],
  ['answer shortened','buyer_answer_mismatch', c => c.rendered.answer = 'No.'],
  ['empty query','invalid_query', c => c.expected.ask.query = ''],
  ['long query','invalid_query', c => c.expected.ask.query = 'x'.repeat(10001)],
  ['legacy string context','invalid_context', c => c.expected.ask.context = 'US'],
  ['large context in bytes','invalid_context', c => c.expected.ask.context.intent = '界'.repeat(2800)],
  ['global ID','invalid_catalog_ids', c => c.expected.ask.ids = ['gid://shopify/p/123']],
  ['too many IDs','invalid_catalog_ids', c => c.expected.ask.ids = Array(11).fill('gid://shopify/Product/2')]
];
for (const code of ['ask_unavailable','ask_rate_limited','invalid_input','unsupported_id','id_limit_exceeded','not_found']) {
  cases.push(['message ' + code, code, (c,s) => s.messages = [{code}]]);
}
for (const [name, reason, edit] of cases) {
  test(name, () => {
    const c = jacket();
    edit(c, c.call.reply.result.structuredContent);
    const report = check(c);
    assert.equal(report.reason, reason);
    assert.equal(report.ok, false);
    assert.equal(report.buyer.source, null);
    assert.match(report.buyer.answer, /check with the store/);
  });
}
