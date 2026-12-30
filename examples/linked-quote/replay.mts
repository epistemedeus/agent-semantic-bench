import assert from "node:assert/strict";
import { buildApp } from "./src/app.js";
import { StaticAccountResolver, SCOPE_CART_MANAGE, SCOPE_CHECKOUT_MANAGE } from "./src/ucp/accounts.js";

// SG-220 and simulated Acme from test/checkout.test.ts. No listener.
const line_items = [{ item: { id: "SG-220" }, quantity: 10 }];
const cart = "/ucp/carts", checkout = "/ucp/checkout-sessions";
const runs = [];
for (const scenario of ["checkout", "cart", "cart-get", "old-id", "pending", "both-accepted"]) {
  const app = buildApp({
    backend: {
      searchProducts: async () => [],
      getProducts: async ids => ids.filter(id => id === "SG-220").map(id => ({
        id, title: "Safety gloves", description: "", categories: [],
        price: { amount: 4800, currency: "USD" }, stock: { status: "in_stock" as const }
      }))
    },
    accounts: new StaticAccountResolver({
      "tok-acme": { account: { id: "acme_industrial", name: "Acme" },
        scopes: [SCOPE_CART_MANAGE, SCOPE_CHECKOUT_MANAGE] }
    }),
    publicOrigin: "https://agents.supplier.example", storefrontOrigin: "https://supplier.example",
    now: () => new Date("2026-11-25T12:00:00Z")
  });
  const steps = [];
  const names = new Map<string,string>();
  const label = (id:string) => names.get(id) ?? id;
  async function call(method:"POST"|"GET"|"PUT", url:string, payload?:any) {
    const key = method === "GET" ? null : scenario + "-" + (steps.length + 1);
    const res = await app.inject({ method, url, headers: {
      "ucp-agent": 'profile="https://agent.example/profile.json"', authorization: "Bearer tok-acme",
      ...(key ? { "idempotency-key": key } : {})
    }, ...(payload ? { payload } : {}) });
    const b = res.json(), q = b.quote;
    assert.equal(res.headers["idempotent-replayed"], undefined);
    assert.equal(res.statusCode, method === "POST" && steps.length < 2 ? 201 : 200);
    assert.equal(b.ucp.version, "2026-08-25");
    assert.equal(b.currency, "USD");
    assert.deepEqual(b.line_items.map(l => [l.item.id,l.quantity,l.item.price]), [["SG-220",10,4800]]);
    assert(b.id);
    assert.equal(b.status, url.startsWith(cart) ? undefined : "ready_for_complete");
    if (steps.length < 2) names.set(b.id, steps.length ? "Checkout" : "Cart");
    assert.equal(label(b.id), url.startsWith(cart) ? "Cart" : "Checkout");
    if (method !== "POST") assert(url.endsWith("/"+b.id));
    if (steps.length === 0) { assert(q.id); names.set(q.id,"A"); }
    if (steps.length === 3 && q.id) names.set(q.id,"B");
    const totals = Object.fromEntries(b.totals.map(t => [t.type,t.amount]));
    assert.equal(Object.keys(totals).length,b.totals.length);
    assert.equal(totals.subtotal,48000);
    assert.equal(totals.quote,q.status === "accepted" ? q.subtotal - 48000 : undefined);
    assert.equal(totals.total,48000 + (totals.quote ?? 0));
    const row = {
      method, path: url.split("/").map(label).join("/"), key,
      ...(payload ? {body:JSON.parse(JSON.stringify(payload, (_,v) => typeof v === "string" ? label(v) : v))} : {}),
      http:res.statusCode, replay:res.headers["idempotent-replayed"] ?? null,
      id:label(b.id), status:b.status ?? null,
      quote:{...q,id:label(q.id), ...(q.accepted_id ? {accepted_id:label(q.accepted_id)} : {})},
      totals, messages:(b.messages ?? []).map(m => {
        let content = m.content;
        for (const [id,alias] of names) content = content.replaceAll(id,alias);
        return {...m,content};
      })
    };
    steps.push(row);
    return b;
  }
  try {
    const initial = scenario === "both-accepted" ? {subtotal:47500} : {};
    const c = await call("POST",cart,{line_items,quote:{proposal:initial}});
    const ref = {cart_id:c.id};
    const x = await call("POST",checkout,ref);
    const C = cart+"/"+c.id, X = checkout+"/"+x.id;
    assert.equal(c.quote.id,x.quote.id);
    await call("GET",C);
    const tryA = scenario === "old-id" || scenario === "pending";
    const onCheckout = scenario === "checkout" || tryA;
    const subtotal = scenario === "pending" ? 45000 : 47000;
    const b = await call("PUT",onCheckout ? X : C,{line_items,quote:{proposal:{subtotal}}});
    assert.notEqual(b.quote.id,c.quote.id);
    assert.equal(b.quote.status,scenario === "pending" ? "pending" : "accepted");
    assert.equal(b.quote.proposal.subtotal,subtotal);
    assert.deepEqual((await call("GET",C)).quote,b.quote);
    if (tryA) {
      const attempt = await call("PUT",C,{line_items,quote:{accepted_id:c.quote.id}});
      assert.deepEqual(attempt.messages.map(m => m.code),["quote_changed"]);
      assert.deepEqual(attempt.quote,b.quote);
      await call("GET",C);
    }
    // No Checkout read between the Cart update and reconversion in the Create runs.
    const returned = scenario === "cart-get" ? await call("GET",X) : await call("POST",checkout,ref);
    assert.equal(returned.id,x.id);
    // Regression expectations for this revision, not protocol requirements.
    const expected = onCheckout ? b.quote : c.quote;
    assert.deepEqual(returned.quote,expected);
    for (const path of [C,X,C]) assert.deepEqual((await call("GET",path)).quote,expected);
    runs.push({scenario,steps});
  } finally { await app.close(); }
}
console.log(JSON.stringify({gateway:"05b2d7fe882269067122da9d8f626b2f11cbdece",ucp:"2026-08-25",
  currency:"USD",unit:4800,line_items, runs},null,2));
