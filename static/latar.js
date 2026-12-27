const windCanvas = document.getElementById('village-wind');
const flockCanvas = document.getElementById('village-flock');
const flock = flockCanvas.getContext('2d');
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
const appRoot = document.getElementById('app');
const image = new Image();

let wind;
let width = 0;
let height = 0;
let birdScale = 1;
let login = Boolean(appRoot.querySelector('.auth'));
let request = 0;
let time = 0;
let lastFrame;

const vertexSource = `
  attribute vec2 position;
  varying vec2 uv;
  void main() {
    gl_Position = vec4(position, 0.0, 1.0);
    uv = vec2(position.x + 1.0, 1.0 - position.y) * 0.5;
  }
`;
const fragmentSource = `
  precision mediump float;
  uniform sampler2D landscape;
  uniform vec4 crop;
  uniform float time;
  varying vec2 uv;

  float patch(vec2 point, vec2 center, vec2 radius) {
    return 1.0 - smoothstep(0.25, 1.0, length((point - center) / radius));
  }

  void main() {
    vec2 point = crop.xy + uv * crop.zw;
    // Weight the crowns and foreground so buildings and trunks remain anchored.
    float palm = max(patch(point, vec2(0.25, 0.40), vec2(0.077, 0.100)),
                     patch(point, vec2(0.62, 0.34), vec2(0.093, 0.112)));
    float grove = patch(point, vec2(0.89, 0.56), vec2(0.14, 0.097)) * 0.45;
    float grass = smoothstep(0.68, 0.92, point.y);
    float gust = sin(point.x * 12.0 - point.y * 18.0 - time * 1.7);
    float ripples = sin(point.x * 27.0 + point.y * 43.0 - time * 2.4 + gust);
    float sway = sin(time * 1.7 + point.x * 8.0) + 0.3 * sin(time * 3.8 + point.y * 29.0);
    vec2 offset = vec2((palm + grove) * sway * 0.006 + grass * (gust + ripples * 0.4) * 0.0026,
                       palm * sway * 0.002 + grass * ripples * 0.0016);
    vec3 pixel = texture2D(landscape, point + offset).rgb;
    pixel *= 1.0 + grass * (gust * 0.084 + ripples * 0.023);
    gl_FragColor = vec4(pixel, 1.0);
  }
`;

function compile(gl, type, source) {
  const shader = gl.createShader(type);
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (gl.getShaderParameter(shader, gl.COMPILE_STATUS)) return shader;
  gl.deleteShader(shader);
  return null;
}

function createWind() {
  const gl = windCanvas.getContext('webgl', {alpha: false, antialias: false, depth: false});
  if (!gl) return;
  const vertex = compile(gl, gl.VERTEX_SHADER, vertexSource);
  const fragment = compile(gl, gl.FRAGMENT_SHADER, fragmentSource);
  if (!vertex || !fragment) return;
  const program = gl.createProgram();
  gl.attachShader(program, vertex);
  gl.attachShader(program, fragment);
  gl.linkProgram(program);
  gl.deleteShader(vertex);
  gl.deleteShader(fragment);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return;

  gl.useProgram(program);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  const position = gl.getAttribLocation(program, 'position');
  gl.enableVertexAttribArray(position);
  gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);
  gl.activeTexture(gl.TEXTURE0);
  gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.uniform1i(gl.getUniformLocation(program, 'landscape'), 0);
  wind = {gl, crop: gl.getUniformLocation(program, 'crop'), time: gl.getUniformLocation(program, 'time')};
  resize();
}

function resize() {
  width = flockCanvas.clientWidth;
  height = flockCanvas.clientHeight;
  if (!width || !height) return;
  const resolution = Math.min(1, Math.sqrt(900000 / (width * height)));
  flockCanvas.width = Math.round(width * resolution);
  flockCanvas.height = Math.round(height * resolution);
  birdScale = Math.min(1, width / 650);
  flock?.setTransform(resolution, 0, 0, resolution, 0, 0);
  if (wind) {
    const cover = Math.max(width / image.width, height / image.height);
    const cropWidth = width / (cover * image.width);
    const cropHeight = height / (cover * image.height);
    windCanvas.width = flockCanvas.width;
    windCanvas.height = flockCanvas.height;
    wind.gl.viewport(0, 0, windCanvas.width, windCanvas.height);
    wind.gl.uniform4f(wind.crop, (1 - cropWidth) * .54, (1 - cropHeight) * .5, cropWidth, cropHeight);
  }
  drawScene();
}

function drawBird(x, y, size, bank, stroke, alpha, direction) {
  flock.save();
  flock.translate(x, y);
  flock.rotate(bank);
  flock.scale(direction * size, size);
  flock.globalAlpha = alpha;
  flock.fillStyle = '#C8D9BE';

  // The two wing tips flex as they rise instead of rotating as rigid triangles.
  for (const side of [-1, 1]) {
    const lift = stroke * (4.2 + side * bank * 2.0);
    const reach = side * (10.5 - Math.abs(stroke) * 1.6);
    flock.beginPath();
    flock.moveTo(.3, 0);
    flock.bezierCurveTo(side * 3, -2.0 + lift * .45, reach * .74, lift - 1.9, reach, lift - .5);
    flock.quadraticCurveTo(reach * .57, lift + .7, side * 2.5, 2);
    flock.quadraticCurveTo(side * .9, 2.4, .3, 0);
    flock.fill();
  }
  flock.beginPath();
  flock.ellipse(0, 1.1, .9, 2.3, -.19, 0, Math.PI * 2);
  flock.fill();
  flock.restore();
}

function drawScene() {
  if (wind && !windCanvas.hidden) {
    wind.gl.uniform1f(wind.time, time);
    wind.gl.drawArrays(wind.gl.TRIANGLE_STRIP, 0, 4);
  }
  if (!flock) return;
  flock.clearRect(-1, -1, width + 2, height + 2);
  for (let index = 0; index < 12; index++) {
    const group = Math.floor(index / 4);
    const member = index % 4;
    const direction = group === 1 ? -1 : 1;
    const progress = (time / (20 + group * 4) + .18 + group * .29 - member * .043) % 1;
    const track = direction === 1 ? progress : 1 - progress;
    const x = login ? width * (.49 + .54 * track) : (width + 40) * track - 20;
    const base = login ? 25 + 11 * group : Math.min(height * .17, 107) + group * 23;
    const separation = (member % 2 ? -1 : 1) * (member + 1) * (login ? 2.1 : 4.4);
    const y = base + separation + Math.sin(track * Math.PI * 2 + group) * (login ? 4 : 13)
      + Math.sin(time * 1.21 + index * 1.8) * (login ? 1.1 : 2.5);
    const glide = .24 + .76 * Math.pow(.5 + .5 * Math.sin(time * 1.4 + index * .73), 2);
    const stroke = Math.sin(time * (10.4 + member * 1.2) + index * 1.9) * glide;
    const fade = Math.max(0, Math.min(1, progress * 12, (1 - progress) * 12));
    const size = birdScale * (.68 + member * .12 - group * .06);
    drawBird(x, y, size, Math.sin(track * 7 + index) * .13, stroke, fade * (.54 - group * .075), direction);
  }
}

function animate(now) {
  if (lastFrame === undefined || now - lastFrame >= 31) {
    time += lastFrame === undefined ? 0 : Math.min((now - lastFrame) / 1000, .09);
    lastFrame = now;
    drawScene();
  }
  request = requestAnimationFrame(animate);
}

function updatePlayback() {
  cancelAnimationFrame(request);
  lastFrame = undefined;
  windCanvas.hidden = !wind || reducedMotion.matches;
  drawScene();
  if (!document.hidden && !reducedMotion.matches) request = requestAnimationFrame(animate);
}

new MutationObserver(() => {
  login = Boolean(appRoot.querySelector('.auth'));
  if (reducedMotion.matches) drawScene();
}).observe(appRoot, {childList: true});

windCanvas.addEventListener('webglcontextlost', event => {
  event.preventDefault();
  wind = undefined;
  updatePlayback();
});
windCanvas.addEventListener('webglcontextrestored', () => {
  createWind();
  updatePlayback();
});
image.addEventListener('load', () => {
  createWind();
  updatePlayback();
});
image.src = new URL('./latar-desa.webp', import.meta.url).href;
window.addEventListener('resize', resize);
document.addEventListener('visibilitychange', updatePlayback);
reducedMotion.addEventListener('change', updatePlayback);
resize();
updatePlayback();
