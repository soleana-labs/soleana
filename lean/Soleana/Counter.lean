prelude
import Init.Data.Nat.Lemmas

namespace Soleana.Counter

def increment (n : Nat) : Nat × Nat :=
  if n < 255 then (n + 1, 0) else (n, 2)

theorem overflow (n : Nat) (full : 255 ≤ n) : increment n = (n, 2) := by
  simp [increment, Nat.not_lt.mpr full]

end Soleana.Counter
