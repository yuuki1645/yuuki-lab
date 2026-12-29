import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

test("existing sole panel displays measured corners, saturation and missing ADC", async () => {
  const server = await createServer({ server: { middlewareMode: true }, appType: "custom" });
  try {
    const { RightFootSole } = await server.ssrLoadModule("/src/features/m5-telemetry/RightFootSole.tsx");
    const sample = {
      ok: true, seq: 1, mask: 15, force_kg: 2.27,
      corners: {
        top_left: { force_kg: 0 }, top_right: { force_kg: .07 },
        bottom_left: { force_kg: 2, saturated: true }, bottom_right: { force_kg: .2 },
      },
    };
    const html = renderToStaticMarkup(createElement(RightFootSole, { sample, title: "右足裏" }));
    assert.match(html, /つま先左<\/span><span[^>]+>0\.00/);
    assert.match(html, /つま先右<\/span><span[^>]+>0\.07/);
    assert.match(html, /かかと左<\/span><span[^>]+>2\.00\+/);
    assert.match(html, /かかと右<\/span><span[^>]+>0\.20/);
    assert.match(html, /≥2\.27/);
    assert.doesNotMatch(html, /class="m5-foot__cop"/);

    const missing = renderToStaticMarkup(createElement(RightFootSole, {
      sample: null, title: "左足裏", identity: { status: "device_error", error: 64 },
    }));
    assert.match(missing, /左足裏四隅の圧力/);
    assert.match(missing, /ADC未取得/);
    assert.match(missing, /—/);
    assert.doesNotMatch(missing, /2\.27/);

    const normal = { ...sample, force_kg: .47,
      corners: { ...sample.corners, bottom_left: { force_kg: .2 } } };
    assert.match(renderToStaticMarkup(createElement(RightFootSole, { sample: normal })), /class="m5-foot__cop"/);
  } finally {
    await server.close();
  }
});
