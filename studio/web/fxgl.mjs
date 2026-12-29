// Graphics-card filters (layer styles, grain, chromatic aberration, pixelate, posterize): small WebGL passes run on a layer's
// pixels. One hidden WebGL canvas is reused for every layer and frame; the result is drawn back with drawImage.
// Colours are kept un-premultiplied (straight alpha) the whole way, like the canvas they come from.
const VERT = `attribute vec2 p; varying vec2 uv; void main(){ uv = p * 0.5 + 0.5; gl_Position = vec4(p, 0.0, 1.0); }`;
const HEAD = `precision highp float; varying vec2 uv; uniform sampler2D src; uniform vec2 res; uniform float a; uniform float b;
  uniform float c; uniform vec3 col; uniform vec3 col2; uniform vec4 box;
  float A(vec2 q){ return texture2D(src, q).a; }`;
// Photoshop-style layer styles (a, b, c = the settings in pixels / radians / 0..1; col, col2 = colours)
const STYLES = {
  // outline outside the shape: the most alpha within a disc of radius a, in col, under the layer
  stroke: `${HEAD}
    void main(){ vec4 s = texture2D(src, uv); float m = s.a;
      if (s.a > 0.999) { gl_FragColor = s; return; }
      for (int i = 0; i < 24; i++) { float g = float(i) * 0.261799;
        for (int j = 1; j <= 3; j++) m = max(m, A(uv + vec2(cos(g), sin(g)) * a * float(j) / 3.0 / res)); }
      float oa = m * c, al = s.a + oa * (1.0 - s.a);
      gl_FragColor = vec4((s.rgb * s.a + col * oa * (1.0 - s.a)) / max(al, 1e-4), al); }`,
  // light from angle b: a height map from the alpha softened over a; its slope lights or shades the edge
  bevel: `${HEAD}
    float H(vec2 q){ float h = A(q); for (int i = 0; i < 12; i++) { float g = float(i) * 0.523599;
      h += A(q + vec2(cos(g), sin(g)) * a * 0.6 / res); } return h / 13.0; }
    void main(){ vec4 s = texture2D(src, uv); vec2 px = 1.5 / res;
      if (s.a < 0.001) { gl_FragColor = s; return; }
      float hx = H(uv + vec2(px.x, 0.0)) - H(uv - vec2(px.x, 0.0)), hy = H(uv + vec2(0.0, px.y)) - H(uv - vec2(0.0, px.y));
      vec3 n = normalize(vec3(-hx * c * a * 0.5, -hy * c * a * 0.5, 1.0)), L = normalize(vec3(cos(b), sin(b), 1.0));
      float sh = (dot(n, L) - L.z) * 2.5;
      vec3 rgb = sh > 0.0 ? mix(s.rgb, col, min(sh, 1.0)) : mix(s.rgb, col2, min(-sh, 1.0));
      gl_FragColor = vec4(rgb, s.a); }`,
  // shadow cast inside from the edge facing the light (a = distance, b = angle, box.x = softness, c = opacity)
  innershadow: `${HEAD}
    void main(){ vec4 s = texture2D(src, uv); if (s.a < 0.001) { gl_FragColor = s; return; }
      vec2 o = vec2(cos(b), sin(b)) * a / res; float occ = A(uv + o);
      for (int i = 0; i < 8; i++) { float g = float(i) * 0.785398; occ += A(uv + o + vec2(cos(g), sin(g)) * box.x / res); }
      float k = s.a * (1.0 - occ / 9.0) * c; gl_FragColor = vec4(mix(s.rgb, col, k), s.a); }`,
  // glow along the inside of the edge: where the shape thins within radius a
  innerglow: `${HEAD}
    void main(){ vec4 s = texture2D(src, uv); float mn = s.a; if (s.a < 0.001) { gl_FragColor = s; return; }
      for (int i = 0; i < 16; i++) { float g = float(i) * 0.392699;
        mn = min(mn, A(uv + vec2(cos(g), sin(g)) * a / res)); mn = min(mn, A(uv + vec2(cos(g), sin(g)) * a * 0.5 / res)); }
      gl_FragColor = vec4(mix(s.rgb, col, s.a * (1.0 - mn) * c), s.a); }`,
  overlay: `${HEAD} void main(){ vec4 s = texture2D(src, uv); gl_FragColor = vec4(mix(s.rgb, col, c), s.a); }`,
  // across the layer's box (box = x0, y0, x1, y1 in 0..1), at angle b
  gradient: `${HEAD}
    void main(){ vec4 s = texture2D(src, uv); vec2 d = vec2(cos(b), sin(b)), q = (uv - box.xy) / max(box.zw - box.xy, vec2(1e-4));
      float t = clamp(dot(q - 0.5, d) / (abs(d.x) * 0.5 + abs(d.y) * 0.5) * 0.5 + 0.5, 0.0, 1.0);
      gl_FragColor = vec4(mix(s.rgb, mix(col, col2, t), c), s.a); }`,
};
const FRAG = {
  // a = amount (0..1), b = grain size in pixels; seeded per frame via the uniform "seed"
  grain: `${HEAD} uniform float seed;
    float h(vec2 q){ return fract(sin(dot(q, vec2(12.9898, 78.233)) + seed) * 43758.5453); }
    void main(){ vec4 c = texture2D(src, uv); float n = h(floor(uv * res / max(b, 1.0))) - 0.5;
      gl_FragColor = vec4(clamp(c.rgb + n * a, 0.0, 1.0), c.a); }`,
  // a = offset in pixels, b = angle in radians: red one way, blue the other
  rgbsplit: `${HEAD}
    void main(){ vec2 o = vec2(cos(b), sin(b)) * a / res;
      vec4 r = texture2D(src, uv + o), g = texture2D(src, uv), bl = texture2D(src, uv - o);
      float al = max(max(r.a, g.a), bl.a);
      vec3 rgb = vec3(r.r * r.a, g.g * g.a, bl.b * bl.a) / max(al, 1e-4);
      gl_FragColor = vec4(rgb, al); }`,
  // a = block size in pixels
  pixelate: `${HEAD}
    void main(){ vec2 s = vec2(max(a, 1.0)) / res; gl_FragColor = texture2D(src, (floor(uv / s) + 0.5) * s); }`,
  // a = levels
  posterize: `${HEAD}
    void main(){ vec4 c = texture2D(src, uv); float n = max(a, 2.0) - 1.0; gl_FragColor = vec4(floor(c.rgb * n + 0.5) / n, c.a); }`,
};

Object.assign(FRAG, STYLES);
let gl = null, glCanvas = null, progs = {}, quad = null;
function setup() {
  if (gl && gl.isContextLost()) (gl = null), (progs = {}); // the graphics driver reset: make a new one
  if (gl !== null) return !!gl;
  glCanvas = document.createElement("canvas");
  gl = glCanvas.getContext("webgl", { premultipliedAlpha: false, preserveDrawingBuffer: true, alpha: true }) || false;
  if (!gl) return false;
  quad = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, quad);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  const sh = (type, src) => {
    const s = gl.createShader(type);
    gl.shaderSource(s, src);
    gl.compileShader(s);
    return s;
  };
  for (const [k, src] of Object.entries(FRAG)) {
    const p = gl.createProgram();
    gl.attachShader(p, sh(gl.VERTEX_SHADER, VERT));
    gl.attachShader(p, sh(gl.FRAGMENT_SHADER, src));
    gl.linkProgram(p);
    if (gl.getProgramParameter(p, gl.LINK_STATUS)) progs[k] = p;
  }
  return true;
}
const tex = () => {
  const t = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, t);
  for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]])
    gl.texParameteri(gl.TEXTURE_2D, k, v);
  return t;
};

// Run passes [{type, a, b, seed}] over the pixels of `source` (a canvas). Returns a canvas with the result,
// or `source` unchanged if WebGL isn't available.
export function runPasses(source, passes) {
  passes = passes.filter((p) => FRAG[p.type]);
  if (!passes.length || !setup() || !passes.every((p) => progs[p.type])) return source;
  const W = source.width, H = source.height;
  glCanvas.width = W;
  glCanvas.height = H;
  gl.viewport(0, 0, W, H);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
  let src = tex();
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);
  const temps = [src];
  passes.forEach((p, i) => {
    const last = i === passes.length - 1;
    let fb = null, out = null;
    if (!last) {
      out = tex();
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, W, H, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
      fb = gl.createFramebuffer();
      gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, out, 0);
      temps.push(fb, out);
    } else gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    const prog = progs[p.type];
    gl.useProgram(prog);
    const loc = gl.getAttribLocation(prog, "p");
    gl.bindBuffer(gl.ARRAY_BUFFER, quad);
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, src);
    gl.uniform1i(gl.getUniformLocation(prog, "src"), 0);
    gl.uniform2f(gl.getUniformLocation(prog, "res"), W, H);
    gl.uniform1f(gl.getUniformLocation(prog, "a"), p.a || 0);
    gl.uniform1f(gl.getUniformLocation(prog, "b"), p.b || 0);
    gl.uniform1f(gl.getUniformLocation(prog, "c"), p.c ?? 1);
    gl.uniform3fv(gl.getUniformLocation(prog, "col"), p.col || [0, 0, 0]);
    gl.uniform3fv(gl.getUniformLocation(prog, "col2"), p.col2 || [0, 0, 0]);
    gl.uniform4fv(gl.getUniformLocation(prog, "box"), p.box || [0, 0, 1, 1]);
    const sl = gl.getUniformLocation(prog, "seed");
    if (sl) gl.uniform1f(sl, p.seed || 0);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    if (out) src = out;
  });
  for (const o of temps) (o instanceof WebGLFramebuffer ? gl.deleteFramebuffer(o) : gl.deleteTexture(o));
  if (gl.isContextLost()) return source; // lost mid-way: better unfiltered than missing
  return glCanvas;
}
