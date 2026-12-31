import saved from './shopify.json' with { type:'json' };
import { mockAsk } from './ucp-mcp-adapter.mjs';
import { callRequest, listRequest } from './check.mjs';

const store = 'https://store.example.com';
const profile = saved.list.params.arguments.meta['ucp-agent'].profile;
const source = store + '/policies/refund-policy';

function fixture(expected, structuredContent, rendered) {
  // Synthetic business discovery, list result and outer call envelope.
  const business = structuredClone(saved.agent);
  business.ucp.services['dev.ucp.common'][0].endpoint = store + '/api/ucp/mcp';
  Object.assign(business.ucp.capabilities['dev.ucp.common.ask'][0], {
    spec:'https://ucp.dev/draft/specification/common/ask/',
    schema:'https://ucp.dev/draft/schemas/common/ask.json'
  });
  const c = { store, profile, agent:structuredClone(saved.agent), business, expected };
  const rpc = mockAsk({ profile, ask:expected.ask, structuredContent });
  const exchange = request => ({
    url:store + '/api/ucp/mcp', method:'POST', request, status:200, reply:rpc(request)
  });
  c.list = exchange(listRequest(profile));
  c.call = exchange(callRequest(c));
  c.rendered = rendered;
  return c;
}

// The examples in shopify.json are static excerpts. Never contact this host.
export function reference() {
  const expected = {
    ask:structuredClone(saved.call.params.arguments.ask),
    condition:'unused and in their original packaging',
    answer:'You can return eligible items within 30 days of delivery. Items must be unused and in their original packaging.',
    source
  };
  return fixture(expected, saved.structuredContent, { answer:expected.answer, source });
}

export function jacket() {
  // Synthetic rule: discounted jackets must be unworn with tags attached within 14 days.
  const expected = {
    ask:{
      query:'My sale jacket arrived five days ago. It is unworn, but I removed the tags. Can I return it?',
      context:{ address_country:'US', language:'en' }
    },
    condition:'the tags must still be attached',
    answer:'No. Within 14 days of delivery, sale jackets must be unworn and the tags must still be attached.',
    source
  };
  return fixture(expected, {
    ucp:{ version:'draft' },
    answer:{ plain:'No. Within 14 days of delivery, sale jackets must be unworn and the tags must still be attached.' },
    links:[{ type:'refund_policy', url:source, title:'Refund policy' }]
  }, {
    answer:'No. Within 14 days of delivery, sale jackets must be unworn and the tags must still be attached.',
    source
  });
}

export function scenario(name) {
  const c = name === 'reference' ? reference() : jacket();
  const { result } = c.call.reply;
  const sc = result.structuredContent;
  switch (name) {
    case 'reference': case 'jacket': break;
    case 'unlisted': c.list.reply.result.tools = []; break;
    case 'unavailable':
      sc.answer.plain = 'An answer is unavailable.';
      sc.messages = [{type:'error', severity:'recoverable', code:'ask_unavailable', content:'Try again later.'}];
      delete sc.links;
      break;
    case 'ambiguous': sc.answer.plain = 'You might be able to return it within 14 days.'; break;
    case 'contradiction': sc.answer.plain += ' An exception means you can return it anyway.'; break;
    case 'uncited': sc.links = [structuredClone(saved.structuredContent.links[0])]; break;
    case 'trimmed': c.rendered.answer = 'Returns are accepted within 14 days.'; break;
    default: throw new TypeError('unknown_example');
  }
  result.content[0].text = JSON.stringify(sc);
  return c;
}
