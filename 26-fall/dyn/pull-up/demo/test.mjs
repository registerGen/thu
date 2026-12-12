import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { presetSettings, simulate } from "./sim.mjs";

const model = JSON.parse(readFileSync(process.argv[2], "utf8"));
const neutral = [100, 100, 100];
test("presets identify the course report's v3 winners", () => {
  assert.equal(model.archive_version, "v3");
  assert.equal(model.presets.work.sha256,
    "0648202dbd283cf1877d25f054d893f2c20fe3a6477acf94cebfd6a224c16d36");
  assert.equal(model.presets.torque.sha256,
    "0d4f1616cfe4447fcfde2263b44266a11bac1ff01a94a9c7bc88da43a6e1a3d2");
});
for (const [name, preset] of Object.entries(model.presets)) {
  test(`${name} matches archived replay`, () => {
    const settings = presetSettings(name);
    assert.deepEqual(settings, { preset: name, effort: neutral, timing: neutral });
    const result = simulate(model, settings.preset, settings.effort, settings.timing);
    assert.notEqual(result.finish, null);
    assert.ok(Math.abs(result.finish - preset.finish) <= 0.002);
    for (const key of ["work", "burden"]) {
      assert.ok(Math.abs(result[key] / preset[key] - 1) <= 0.005);
    }
  });
}

test("opening setting misses and changing hip effort clears the hold", () => {
  const settings = presetSettings("challenge");
  assert.deepEqual(settings, { preset: "work", effort: [100, 100, 101], timing: neutral });
  const opening = simulate(model, settings.preset, settings.effort, settings.timing);
  assert.equal(opening.finish, null);
  assert.ok(opening.longest > 0.08 && opening.longest < model.hold);
  assert.notEqual(simulate(model, "work", neutral, neutral).finish, null);
  settings.effort[2] = 99;
  assert.notEqual(simulate(model, settings.preset, settings.effort, settings.timing).finish, null);
  assert.equal(presetSettings("challenge").effort[2], 101);
});

test("zero torque stays at the hang with zero cost", () => {
  const result = simulate(model, "work", [0, 0, 0], neutral);
  assert.equal(result.finish, null);
  assert.equal(result.work, 0);
  assert.equal(result.burden, 0);
  assert.ok(result.frames.every(frame => Math.abs(frame.height + 0.605) < 1e-9));
});
