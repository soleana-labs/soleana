import Init

set_option autoImplicit false
namespace Soleana

structure State where
  faucet : Nat
  alice : Nat
  bob : Nat
  fees : Nat
  deriving DecidableEq, Repr

structure Tx where
  sender : Nat
  recipient : Nat
  amount : Nat
  deriving DecidableEq, Repr

def initial : State := ⟨1000000, 0, 0, 0⟩
def State.total (s : State) : Nat := s.faucet + s.alice + s.bob + s.fees

private def route (s : State) : Nat → Nat → Option (Nat × Nat × Nat)
  | 0, 1 => some (s.faucet, s.alice, s.bob)
  | 0, 2 => some (s.faucet, s.bob, s.alice)
  | 1, 0 => some (s.alice, s.faucet, s.bob)
  | 1, 2 => some (s.alice, s.bob, s.faucet)
  | 2, 0 => some (s.bob, s.faucet, s.alice)
  | 2, 1 => some (s.bob, s.alice, s.faucet)
  | _, _ => none

private def restore (x y z f : Nat) : Nat → Nat → State
  | 0, 1 => ⟨x, y, z, f⟩
  | 0, 2 => ⟨x, z, y, f⟩
  | 1, 0 => ⟨y, x, z, f⟩
  | 1, 2 => ⟨z, x, y, f⟩
  | 2, 0 => ⟨y, z, x, f⟩
  | _, _ => ⟨z, y, x, f⟩

-- An invalid request cannot be included. A valid but underfunded transfer still pays one unit.
def execute (s : State) (t : Tx) : Option (State × Nat) := do
  let (x, y, z) ← route s t.sender t.recipient
  if x == 0 || t.amount == 0 then none
  else
    let paid := if t.amount < x then t.amount else 0
    let next := restore (x - 1 - paid) (y + paid) z (s.fees + 1) t.sender t.recipient
    some (next, if paid == 0 then 1 else 0)

theorem conserved {s n : State} {t : Tx} {r : Nat}
    (h : execute s t = some (n, r)) : n.total = s.total ∧ n.fees = s.fees + 1 := by
  rcases t with ⟨a, b, q⟩
  unfold execute at h
  simp only at h
  generalize he : route s a b = sel at h
  cases sel with
  | none => contradiction
  | some p =>
    rcases p with ⟨x, y, z⟩
    simp only [Option.bind_eq_bind, Option.bind] at h
    split at h
    · contradiction
    · simp only [Option.some.injEq, Prod.mk.injEq] at h
      obtain ⟨rfl, rfl⟩ := h
      unfold State.total
      unfold route at he
      split at he <;> simp at he
      all_goals
        obtain ⟨rfl, rfl, rfl⟩ := he
        simp only [restore]
        simp_all only [Bool.or_eq_true, beq_iff_eq, not_or, and_true]
        split <;> omega

inductive Trace : State → List Tx → State → List Nat → Prop where
  | stop (s : State) : Trace s [] s []
  | step (s : State) (t : Tx) (n : State) (r : Nat) (ts : List Tx) (u : State) (rs : List Nat)
      (ok : execute s t = some (n, r)) (tail : Trace n ts u rs) :
      Trace s (t :: ts) u (r :: rs)

theorem Trace.accounting {s u : State} {ts : List Tx} {rs : List Nat} (h : Trace s ts u rs) :
    u.total = s.total ∧ u.fees = s.fees + ts.length ∧ rs.length = ts.length := by
  induction h with
  | stop => simp
  | step _ _ _ _ _ _ _ ok _ ih =>
    obtain ⟨h₁, h₂⟩ := conserved ok
    simp only [List.length_cons]
    omega

-- The envelope digest is a public index. The host checks signatures and the SHA-256 binding.
inductive Block : Nat → Nat → Nat → State → List Tx → State → List Nat → Prop where
  | genesis (binding : Nat) : Block binding 0 0 initial [] initial []
  | next (binding parent : Nat) (s : State) (ts : List Tx) (u : State) (rs : List Nat)
      (trace : Trace s ts u rs) (bounded : ts.length ≤ 8) (supply : u.total = s.total) :
      Block binding parent (parent + 1) s ts u rs

theorem certify (binding parent : Nat) (s : State) (ts : List Tx) (u : State) (rs : List Nat)
    (trace : Trace s ts u rs) (bound : decide (ts.length ≤ 8) = true) :
    Block binding parent (parent + 1) s ts u rs :=
  .next binding parent s ts u rs trace (of_decide_eq_true bound) trace.accounting.1

end Soleana
