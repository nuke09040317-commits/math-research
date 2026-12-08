/- Minimal clean Lean 4 sample for testing `scripts/lean_audit.py`.
   Note: Words like `sorry`, `axiom`, and `native_decide` inside nested comments
   /- nested comment mentioning sorry and debug.skipKernelTC -/
   must NOT trigger false positives under default mode (unless `--strict-comments` is passed).
-/

namespace MathResearchSample

-- Line comment mentioning admit and unsafe should also be ignored by default.
theorem add_comm_nat (a b : Nat) : a + b = b + a :=
  Nat.add_comm a b

theorem zero_add_mul (n : Nat) : (0 + n) * 1 = n := by
  rw [Nat.zero_add, Nat.mul_one]

end MathResearchSample
