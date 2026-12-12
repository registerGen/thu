import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { simulate } from "./sim.mjs";

const model = JSON.parse(readFileSync(process.argv[2], "utf8"));
const neutral = [100, 100, 100];
for (const [name, preset] of Object.entries(model.presets)) {
  test(`${name} matches archived replay`, () => {
    const result = simulate(model, name, neutral, neutral);
    assert.notEqual(result.finish, null);
    assert.ok(Math.abs(result.finish - preset.finish) <= 0.002);
    for (const key of ["work", "burden"]) {
      assert.ok(Math.abs(result[key] / preset[key] - 1) <= 0.005);
    }
  });
}

test("opening setting misses and changing hip effort clears the hold", () => {
  const opening = simulate(model, "work", [100, 100, 101], neutral);
  assert.equal(opening.finish, null);
  assert.ok(opening.longest > 0.08);
  assert.notEqual(simulate(model, "work", [100, 100, 99], neutral).finish, null);
});

test("zero torque stays at the hang with zero cost", () => {
  const result = simulate(model, "work", [0, 0, 0], neutral);
  assert.equal(result.finish, null);
  assert.equal(result.work, 0);
  assert.equal(result.burden, 0);
  assert.ok(result.frames.every(frame => Math.abs(frame.height + 0.605) < 1e-9));
});
