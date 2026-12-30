import Std

/- A comparison gate for the *closed* two-trader fixture. The result is
   expressed in millionths of one test token. No external calls or oracles. -/
namespace Soleana

structure Receipt where
  ann : Nat
  bob : Nat
  deriving Repr, DecidableEq

def Receipt.total (r : Receipt) := r.ann + r.bob

/-- The replay is local. A proposer supplies only the claim, never the replay. -/
def accept (deposited : Nat) (replay : Except UInt64 Receipt) (claim : Receipt) : Bool :=
  match replay with
  | .error _ => false
  | .ok expected => decide (expected = claim ∧ claim.total = deposited)

theorem accept_iff (d : Nat) (r : Except UInt64 Receipt) (c : Receipt) :
    accept d r c = true ↔ r = .ok c ∧ c.total = d := by
  cases r <;> simp [accept]

theorem unique_receipt {d : Nat} {r : Except UInt64 Receipt} {a b : Receipt}
    (ha : accept d r a = true) (hb : accept d r b = true) : a = b := by
  exact Except.ok.inj (((accept_iff d r a).mp ha).1.symm.trans ((accept_iff d r b).mp hb).1)

/-- Shifting even one base unit between traders preserves the aggregate.
    The local equality check must still reject the altered claim. -/
theorem balanced_shift_rejected {d : Nat} {r : Except UInt64 Receipt} {c : Receipt}
    (ok : accept d r c = true) (n : Nat) (pos : 0 < n) (funded : n ≤ c.bob) :
    let altered : Receipt := ⟨c.ann + n, c.bob - n⟩
    altered.total = d ∧ accept d r altered = false := by
  have total := ((accept_iff d r c).mp ok).2
  dsimp [Receipt.total] at total ⊢
  constructor
  · omega
  · apply Bool.eq_false_iff.mpr
    intro ok'
    have h := congrArg Receipt.ann (unique_receipt ok ok')
    dsimp at h
    omega

theorem failed_replay_rejected (d : Nat) (err : UInt64) (c : Receipt) :
    accept d (.error err) c = false := rfl

#print axioms accept_iff
#print axioms unique_receipt
#print axioms balanced_shift_rejected
#print axioms failed_replay_rejected

end Soleana
