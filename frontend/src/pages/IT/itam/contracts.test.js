import assert from "node:assert/strict";
import test from "node:test";
import { validateRemark } from "./contracts.js";

for (const action of ["RETIRE", "EXPORT", "LOST"]) {
  test(`${action} accepts short remarks and still requires text and a reason code`, () => {
    const fields = { reasonCode: "OTHER", conditionGrade: "Fail" };
    assert.equal(validateRemark(action, "Duplicate entry", fields).ok, true);
    assert.equal(validateRemark(action, "X", fields).ok, true);
    assert.equal(validateRemark(action, "   ", fields).ok, false);
    assert.equal(validateRemark(action, "X", { conditionGrade: "Fail" }).ok, false);
  });
}

test("Retirement still requires a condition grade", () => {
  assert.equal(validateRemark("RETIRE", "Broken", { reasonCode: "EOL" }).ok, false);
});
