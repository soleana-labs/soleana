import Soleana

/- Concrete, closed computations checked by Lean's kernel.
   Only the fixtures listed below are covered. -/
namespace Soleana
set_option maxHeartbeats 8000000
set_option maxRecDepth 30000

theorem reference_accepts : accept deposited reference correct = true := by decide +kernel

theorem reference_payout : reference = .ok ⟨150000000, 50000000⟩ :=
  ((accept_iff _ _ _).mp reference_accepts).1

theorem shifted_payout : altered.total = deposited ∧ accept deposited reference altered = false :=
  balanced_shift_rejected reference_accepts 1 (by decide) (by decide)

theorem jump_rejected : errorOf (jump 102) = 104 := by decide +kernel
theorem same_slot_rejected : errorOf (jump 100) = 126 := by decide +kernel
theorem initial_margin_rejected :
    errorOf (cross initial fresh fresh (11 * unitQ)).eval = 107 := by decide +kernel
theorem stale_rejected :
    errorOf (cross initial fresh fresh unitQ false).eval = 106 := by decide +kernel
theorem outside_band_rejected :
    errorOf (cross initial fresh fresh unitQ true (106 * unitQ)).eval = 130 := by decide +kernel

/-- An independent arithmetic expectation for each row, in natural numbers. -/
def rowMatches (size price : Nat) : Bool :=
  match roundTrip (size.toUInt64 * unitQ) (price.toUInt64 * unitQ) with
  | .error _ => false
  | .ok r =>
    r.receipt.ann + size * 100 * 1000000 == (100 + size * price) * 1000000 &&
    r.receipt.bob + size * price * 1000000 == (100 + size * 100) * 1000000 &&
    r.receipt.total == 200000000 &&
    r.initialMargin == size * 10000000 && r.locked == size * 5000000 &&
    r.updates == (if price == 90 then 14 else if price == 110 then 13 else
                  if price == 100 then 0 else 7)

theorem grid_checked :
    [1, 3, 5, 7].all (fun size => [90, 95, 100, 105, 110].all (rowMatches size)) = true := by
  decide +kernel

#print axioms reference_accepts
#print axioms reference_payout
#print axioms shifted_payout
#print axioms jump_rejected
#print axioms same_slot_rejected
#print axioms initial_margin_rejected
#print axioms stale_rejected
#print axioms outside_band_rejected
#print axioms grid_checked
end Soleana
