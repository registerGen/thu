export function presetSettings(name) {
  return {
    preset: name === "challenge" ? "work" : name,
    effort: [100, 100, name === "challenge" ? 101 : 100],
    timing: [100, 100, 100],
  };
}

// Absolute rod coordinates and bilateral moments follow pullup/model/mechanics.py.
export function geometry(model, q) {
  const step = (p, length, angle) => [
    p[0] + length * Math.cos(angle), p[1] + length * Math.sin(angle),
  ];
  const [l1, l2, l3, l4] = model.lengths;
  const bar = [0, 0];
  const elbow = step(bar, l1, q[0]);
  const shoulder = step(elbow, l2, q[1]);
  const trunk = step(shoulder, -model.offset, q[2]);
  const hip = step(trunk, l3, q[2]);
  return [bar, elbow, shoulder, trunk, hip, step(hip, l4, q[3])];
}

function derivative(model, state, torque) {
  const w = state.slice(4, 8);
  const rates = torque.map((_, j) => w[j + 1] - w[j]);
  const [e, s, h] = torque.map((u, j) => u - model.damping[j] * rates[j]);
  const force = [-e, e - s, s - h, h];
  const matrix = model.mass.map((row, i) => {
    let rhs = force[i] - model.gravity[i] * Math.cos(state[i]);
    const values = row.map((value, j) => {
      const delta = state[i] - state[j];
      rhs -= value * Math.sin(delta) * w[j] ** 2;
      return value * Math.cos(delta);
    });
    return [...values, rhs];
  });
  // The mass matrix is symmetric positive definite.
  for (let i = 0; i < 4; i++) {
    for (let j = i + 1; j < 4; j++) {
      const ratio = matrix[j][i] / matrix[i][i];
      for (let k = i + 1; k < 5; k++) matrix[j][k] -= ratio * matrix[i][k];
    }
  }
  const acceleration = Array(4).fill(0);
  for (let i = 3; i >= 0; i--) {
    let rhs = matrix[i][4];
    for (let j = i + 1; j < 4; j++) rhs -= matrix[i][j] * acceleration[j];
    acceleration[i] = rhs / matrix[i][i];
  }
  const positive = torque.reduce((sum, u, j) => sum + Math.max(0, u * rates[j]), 0);
  return [...w, ...acceleration, positive];
}

export function simulate(model, name, effort, timing) {
  const preset = model.presets[name];
  const clocks = timing.map(scale => preset.times.map(t => t * scale / 100));
  const values = effort.map((scale, j) => preset.nodes.map(row =>
    Math.max(-model.caps[j], Math.min(model.caps[j], row[j] * scale / 100))));
  const torque = time => clocks.map((clock, j) => {
    const nodes = values[j];
    let left = 0;
    let right = clock.length - 1;
    if (time >= clock[right]) return nodes[right];
    while (right - left > 1) {
      const middle = (left + right) >> 1;
      if (clock[middle] <= time) left = middle;
      else right = middle;
    }
    return nodes[left] + (nodes[right] - nodes[left]) *
      (time - clock[left]) / (clock[right] - clock[left]);
  });
  let state = [...model.initial, 0];
  let time = 0;
  let burden = 0;
  let start = null;
  let finish = null;
  let longest = 0;
  const height = x => geometry(model, x)[2][1] - model.height;
  let previous = height(state);
  let peak = previous;
  const frames = [{ time, q: state.slice(0, 4), height: previous, hold: 0, torque: torque(0) }];
  const stops = [...new Set(clocks.flat().filter(t => t > 0 && t < model.deadline))]
    .sort((a, b) => a - b);
  stops.push(model.deadline);
  const advance = (x, t, dt) => {
    const add = (rate, step) => x.map((value, j) => value + rate[j] * step);
    const a = derivative(model, x, torque(t));
    const middle = torque(t + dt / 2);
    const b = derivative(model, add(a, dt / 2), middle);
    const c = derivative(model, add(b, dt / 2), middle);
    const d = derivative(model, add(c, dt), torque(t + dt));
    return x.map((value, j) => value + dt * (a[j] + 2*b[j] + 2*c[j] + d[j]) / 6);
  };
  for (const stop of stops) {
    const steps = Math.ceil((stop - time) / 0.0005);
    const from = time;
    for (let step = 1; step <= steps; step++) {
      let end = step === steps ? stop : from + (stop - from) * step / steps;
      let next = advance(state, time, end - time);
      let current = height(next);
      if (!next.every(Number.isFinite)) throw new Error("Simulation diverged.");
      if (previous <= 0 && current > 0) {
        start = time + (end - time) * (-previous) / (current - previous);
      }
      if (start !== null) {
        const aboveUntil = current > 0 ? end :
          time + (end - time) * previous / (previous - current);
        longest = Math.max(longest, Math.min(model.hold, aboveUntil - start));
        if (aboveUntil >= start + model.hold) {
          finish = start + model.hold;
          end = finish;
          next = advance(state, time, end - time);
          current = height(next);
        } else if (current <= 0) {
          start = null;
        }
      }
      const a = torque(time);
      const b = torque(end);
      burden += (end - time) * a.reduce((sum, u, j) =>
        sum + (u*u + u*b[j] + b[j]*b[j]) / 3, 0);
      peak = Math.max(peak, current);
      state = next;
      time = end;
      previous = current;
      frames.push({ time, q: state.slice(0, 4), height: current,
        hold: start === null ? 0 : Math.min(model.hold, time - start), torque: b });
      if (finish !== null) break;
    }
    if (finish !== null) break;
  }
  return { frames, finish, holdStart: finish === null ? null : start,
    work: state[8], burden, longest, peak };
}
