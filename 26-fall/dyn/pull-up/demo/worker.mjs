import { simulate } from "./sim.mjs";

self.onmessage = ({ data }) => {
  try {
    const { model, preset, effort, timing } = data;
    self.postMessage({ result: simulate(model, preset, effort, timing) });
  } catch (error) {
    self.postMessage({ error: error.message });
  }
};
