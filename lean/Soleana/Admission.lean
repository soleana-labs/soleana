prelude
import Soleana.Vault

namespace Soleana.Admission
open Vault
set_option autoImplicit false

structure View where
  funds : Funds
  pool : Nat
  registered : Nat
  targetRegistered : Nat
  deriving DecidableEq

structure Row where
  request : Request
  publisher : Nat
  code : List Nat
  target : List Nat
  before : View
  after : View
  status : Nat
  fee : Nat

def faucet := 0x8a88e3dd7409f195fd52db2d3cba5d72ca6709bf1d94121bf3748801b40f6f5c

def effect (r : Row) : Option (View × Nat × Nat) :=
  let q := r.request
  let s := r.before
  let f := s.funds
  if q.owner = 0 then none
  else if q.entry = 0 then
    if q.signer = faucet ∧ q.source = 0 ∧ q.destination = 0 ∧
        q.amount > 0 ∧ q.amount ≤ s.pool then
      some ({s with pool := s.pool - q.amount, funds := {f with wallet := f.wallet + q.amount}}, 0, 0)
    else none
  else if q.entry = 1 ∨ q.entry = 5 then
    if q.owner = q.signer ∧ q.signer = r.publisher ∧ q.amount = 0 ∧
        q.source ≠ 0 ∧ q.destination = 0 ∧ s.registered = 0 then
      if q.entry = 5 then
        if q.signer = faucet ∧ s = ⟨⟨0, 0, 0, 0⟩, 1000000, 0, 0⟩ ∧
            r.code = [1, 2, 3, 5, 10] then
          some ({s with registered := 1}, 0, 0)
        else none
      else if f.wallet > 0 then some ({s with funds := charge f, registered := 1}, 0, 1)
      else none
    else none
  else if s.registered = 1 ∧ (q.destination = 0 ∨ s.targetRegistered = 1) then
    let result := execute r.code r.target f q
    if result.status = 2 then none
    else some ({s with funds := result.funds}, result.status, result.fee)
  else none

def valid (r : Row) : Bool :=
  decide (effect r = some (r.after, r.status, r.fee)) &&
  r.before.pool + r.before.funds.total == r.after.pool + r.after.funds.total

theorem immutable (r : Row) (prior : r.before.registered = 1) (ok : valid r = true) :
    r.after.registered = 1 := by
  simp [valid, effect, prior] at ok
  obtain ⟨ok, _⟩ := ok
  (repeat' first | split at ok) <;> simp_all
  all_goals rw [← ok.1]

inductive Admission : Nat → List Nat → Prop where
  | absent : Admission 0 []
  | vault (id : Nat) (p : Program) (code : List Nat)
      (safety : Certified p code) : Admission id code

inductive Step : Row → Prop where
  | checked (r : Row) (source : Admission r.request.source r.code)
      (target : Admission r.request.destination r.target) (ok : valid r = true) : Step r

inductive Block : Nat → List Row → Prop where
  | single (digest : Nat) (r : Row) (proof : Step r) : Block digest [r]
  | pair (digest : Nat) (a b : Row) (first : Step a) (second : Step b)
      (deploys : a.request.entry = 1) (also : b.request.entry = 1) : Block digest [a, b]

end Soleana.Admission
