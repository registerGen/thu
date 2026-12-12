import { geometry, presetSettings } from "./sim.mjs";

const get = id => document.getElementById(id);
const colors = ["#ffb85b", "#41dfd0", "#be9aff"];
const joints = ["Elbow", "Shoulder", "Hip"];
const fields = ["effort", "timing"];
const inputs = joints.map((name, j) => {
  const fieldset = document.createElement("fieldset");
  fieldset.className = "joint";
  const legend = document.createElement("legend");
  legend.className = name.toLowerCase();
  legend.textContent = name;
  fieldset.append(legend);
  const controls = fields.map(field => {
    const label = document.createElement("label");
    const output = document.createElement("output");
    const input = document.createElement("input");
    input.type = "range";
    input.id = `${name}-${field}`;
    input.min = field === "effort" ? 90 : 96;
    input.max = field === "effort" ? 110 : 104;
    input.step = field === "effort" ? 1 : 0.5;
    input.value = 100;
    output.htmlFor = input.id;
    label.append(field === "effort" ? "Effort" : "Timing (earlier ↔ later)", output, input);
    fieldset.append(label);
    return { input, output };
  });
  get(j === 2 ? "hip" : "arms").append(fieldset);
  return controls;
});

let model;
let worker;
let preset = "work";
let result;
let playing = false;
let cursor = 0;
let request = 0;
let running = false;
const best = { work: Infinity, burden: Infinity };
const number = (value, digits = 1) => value.toLocaleString(undefined, {
  minimumFractionDigits: digits, maximumFractionDigits: digits,
});

function line(ctx, coordinates, color, width = 1) {
  ctx.beginPath();
  coordinates.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.stroke();
}

function canvasSurface(id, width, height) {
  const canvas = get(id);
  const pixels = canvas.getBoundingClientRect();
  const density = window.devicePixelRatio || 1;
  const backingWidth = Math.max(1, Math.round(pixels.width * density));
  const backingHeight = Math.max(1, Math.round(pixels.height * density));
  if (canvas.width !== backingWidth || canvas.height !== backingHeight) {
    canvas.width = backingWidth;
    canvas.height = backingHeight;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(backingWidth / width, 0, 0, backingHeight / height, 0, 0);
  ctx.clearRect(0, 0, width, height);
  return ctx;
}

function drawBody(q) {
  const ctx = canvasSurface("body", 600, 400);
  const yBar = 110;
  line(ctx, [[16, yBar], [584, yBar]], "#748aa2");
  ctx.fillStyle = "#b2c3d4";
  ctx.font = "17px system-ui";
  ctx.fillText("Bar height", 20, yBar - 10);
  const points = geometry(model, q).map(([x, y]) => [300 + x * 146, yBar - y * 146]);
  ctx.lineCap = "round";
  for (const [a, b] of [[0, 1], [1, 2], [3, 4], [4, 5]]) {
    line(ctx, [points[a], points[b]], "#edf5ff", a === 3 ? 13 : 9);
  }
  line(ctx, [[274, yBar], [326, yBar]], "#edf5ff", 8);
  [1, 2, 4].forEach((index, j) => {
    ctx.beginPath();
    ctx.arc(...points[index], 8, 0, 2 * Math.PI);
    ctx.fillStyle = colors[j];
    ctx.fill();
  });
}

function drawTraces() {
  const ctx = canvasSurface("traces", 1000, 246);
  const x = t => 75 + 895 * t / model.deadline;
  const heightY = h => 25 - 68 * h / 0.65;
  const torqueY = u => 153 - 46 * u / 160;
  ctx.fillStyle = "#b2c3d4";
  ctx.font = "18px system-ui";
  ctx.fillText("0 cm", 6, 31);
  ctx.fillText("0 N·m", 6, 159);
  for (let t = 0; t <= model.deadline; t++) {
    line(ctx, [[x(t), 15], [x(t), 205]], "#394d65");
    ctx.fillText(`${t} s`, x(t) - 10, 228);
  }
  if (result && result.finish !== null) {
    ctx.fillStyle = "#41dfd033";
    ctx.fillRect(x(result.holdStart), 15, x(result.finish) - x(result.holdStart), 190);
  }
  for (const y of [heightY(0), torqueY(0)]) line(ctx, [[75, y], [970, y]], "#748aa2");
  if (!result) return;
  const frames = result.frames.filter((_, i, all) => i % 8 === 0 || i === all.length - 1);
  line(ctx, frames.map(f => [x(f.time), heightY(f.height)]), "#edf5ff", 2);
  colors.forEach((color, j) => {
    line(ctx, frames.map(f => [x(f.time), torqueY(f.torque[j])]), color, 2);
  });
  line(ctx, [[x(cursor), 15], [x(cursor), 205]], "#edf5ff");
}

function render(time) {
  cursor = time;
  let q = model.initial;
  let hold = 0;
  if (result) {
    const { frames } = result;
    let low = 0;
    let high = frames.length - 1;
    while (high - low > 1) {
      const mid = (low + high) >> 1;
      if (frames[mid].time <= time) low = mid;
      else high = mid;
    }
    const fraction = (time - frames[low].time) / (frames[high].time - frames[low].time);
    q = frames[low].q.map((value, i) => value + fraction * (frames[high].q[i] - value));
    hold = frames[low].hold + fraction * (frames[high].hold - frames[low].hold);
  }
  get("hold").value = Math.min(100, hold * 1000);
  get("clock").textContent = `${cursor.toFixed(3)} s`;
  get("seek").value = Math.round(cursor * 1000);
  drawBody(q);
  drawTraces();
}

function pause() {
  playing = false;
  cancelAnimationFrame(request);
  get("play").textContent = "Play";
}

function play() {
  if (!result) return;
  if (playing) return pause();
  const end = result.frames.at(-1).time;
  const start = cursor >= end ? 0 : cursor;
  const wall = performance.now();
  playing = true;
  get("play").textContent = "Pause";
  const tick = now => {
    const time = Math.min(end, start + (now - wall) / 1000);
    render(time);
    if (time < end) request = requestAnimationFrame(tick);
    else pause();
  };
  request = requestAnimationFrame(tick);
}

function refreshInputs() {
  for (const joint of inputs) for (const { input, output } of joint) {
    output.value = `${input.value}%`;
    input.setAttribute("aria-valuetext", `${input.value} percent`);
  }
}

const presetButtons = [...document.querySelectorAll("[data-preset]")];
function choose(name) {
  const settings = presetSettings(name);
  preset = settings.preset;
  presetButtons.forEach(button => {
    button.setAttribute("aria-pressed", String(button.dataset.preset === name));
  });
  inputs.forEach((joint, j) => joint.forEach(({ input }, k) => {
    input.value = settings[fields[k]][j];
  }));
  refreshInputs();
  pause();
  result = undefined;
  get("seek").disabled = get("play").disabled = true;
  get("score").textContent = "";
  get("status").textContent = name === "challenge"
    ? "Try the opening challenge with slightly increased hip effort."
    : "Ready to run the published control.";
  render(0);
}

function setRunning(value) {
  running = value;
  get("run").disabled = value;
  presetButtons.forEach(button => { button.disabled = value; });
  inputs.flat().forEach(({ input }) => { input.disabled = value; });
}

function showError(message) {
  setRunning(false);
  get("status").textContent = message;
}

function showResult(data) {
  setRunning(false);
  if (data.error) return showError(data.error);
  result = data.result;
  const { finish, work, burden, longest, peak, frames } = result;
  get("seek").max = Math.ceil(frames.at(-1).time * 1000);
  get("seek").disabled = get("play").disabled = false;
  get("status").textContent = finish === null
    ? `Missed. Longest hold ${Math.round(longest * 1000)} ms · peak shoulder height ${number(peak * 100)} cm relative to bar.`
    : `Completed in ${number(finish, 3)} s.`;
  get("score").textContent = `${number(work)} J positive work · ${number(burden)} (N·m)²·s squared torque`;
  if (finish !== null) {
    best.work = Math.min(best.work, work);
    best.burden = Math.min(best.burden, burden);
    get("best").textContent = `Session bests · ${number(best.work)} J · ${number(best.burden)} (N·m)²·s`;
  }
  render(0);
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) play();
}

try {
  const response = await fetch("./data.json");
  if (!response.ok) throw new Error("Could not load the published controls.");
  model = await response.json();
  for (const [key, label] of [["work", "Low work"], ["torque", "Low squared torque"]]) {
    const row = get("benchmarks").insertRow();
    const { work, burden, finish } = model.presets[key];
    for (const value of [label, number(work, 2), number(burden, 2), number(finish, 3)]) {
      row.insertCell().textContent = value;
    }
  }
  worker = new Worker(new URL("./worker.mjs", import.meta.url), { type: "module" });
  worker.onmessage = ({ data }) => showResult(data);
  worker.onerror = () => showError("Could not run the simulation. Reload to try again.");
  presetButtons.forEach(button => button.addEventListener("click", () => choose(button.dataset.preset)));
  for (const { input } of inputs.flat()) input.addEventListener("input", () => {
    refreshInputs();
    presetButtons.forEach(button => button.setAttribute("aria-pressed", "false"));
    get("status").textContent = result ? "Settings changed. Showing the previous attempt." : "Ready to run.";
  });
  get("run").addEventListener("click", () => {
    if (running) return;
    pause();
    setRunning(true);
    get("status").textContent = "Simulating…";
    worker.postMessage({ model, preset,
      effort: inputs.map(joint => Number(joint[0].input.value)),
      timing: inputs.map(joint => Number(joint[1].input.value)),
    });
  });
  get("play").addEventListener("click", play);
  get("seek").addEventListener("input", event => {
    pause();
    render(Math.min(result.frames.at(-1).time, Number(event.target.value) / 1000));
  });
  choose("challenge");
  const observer = new ResizeObserver(() => render(cursor));
  observer.observe(get("body"));
  observer.observe(get("traces"));
  function watchDensity() {
    const displayDensity = matchMedia(`(resolution: ${window.devicePixelRatio || 1}dppx)`);
    displayDensity.addEventListener("change", () => {
      render(cursor);
      watchDensity();
    }, { once: true });
  }
  watchDensity();
  get("run").disabled = false;
} catch (error) {
  get("status").textContent = error.message;
}
