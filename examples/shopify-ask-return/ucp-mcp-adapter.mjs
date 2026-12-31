function jsonRpcResult(id, result) {
  return { jsonrpc: "2.0", id: id ?? null, result };
}

function jsonRpcError(id, code, message, data) {
  const err = { code, message };
  if (data !== undefined) err.data = data;
  return { jsonrpc: "2.0", id: id ?? null, error: err };
}

// In-memory MCP double for one recorded question. No transport or merchant lookup.
import { isDeepStrictEqual } from 'node:util';

export function mockAsk({ profile, ask, structuredContent, available = true }) {
  return function handleMcpJsonRpc(request) {
    if (!request || request.jsonrpc !== '2.0' || request.id == null) {
      return jsonRpcError(null, -32600, 'Expected a JSON-RPC request');
    }
    const { id, method, params } = request;
    const args = params?.arguments;
    if (!profile || args?.meta?.['ucp-agent']?.profile !== profile) {
      return jsonRpcError(id, -32602, 'Check the agent profile');
    }
    if (method === 'tools/list') {
      const tool = {
        name: 'ask_business',
        inputSchema: {
          type: 'object', required: ['meta', 'ask'],
          properties: { meta: { type: 'object' }, ask: { type: 'object' } }
        }
      };
      return jsonRpcResult(id, { tools: available ? [tool] : [] });
    }
    if (method !== 'tools/call') return jsonRpcError(id, -32601, 'Unsupported method');
    if (!available || params.name !== 'ask_business' || !isDeepStrictEqual(args.ask, ask)) {
      return jsonRpcError(id, -32602, 'Unexpected tool or question');
    }
    const structured = structuredClone(structuredContent);
    return jsonRpcResult(id, {
      content: [{ type: "text", text: JSON.stringify(structured) }],
      structuredContent: structured,
      isError: false
    });
  };
}
