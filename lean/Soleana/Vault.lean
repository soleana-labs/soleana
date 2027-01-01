prelude
import Init.Omega
import Init.Data.List.Basic

namespace Soleana.Vault
set_option autoImplicit false

structure Program where
  deposit : Nat
  withdraw : Nat
  migrate : Nat
  amounts : List Nat

def compile (p : Program) : List Nat :=
  p.deposit :: p.withdraw :: p.migrate :: p.amounts

def ascending (prev : Nat) : List Nat → Bool
  | [] => true
  | n :: ns => decide (prev < n ∧ n ≤ 255) && ascending n ns

def supported (p : Program) : Bool :=
  p.deposit == 1 && p.withdraw == 2 && p.migrate == 3 &&
  !p.amounts.isEmpty && decide (p.amounts.length ≤ 8) && ascending 0 p.amounts

structure Funds where
  wallet : Nat
  escrow : Nat
  destination : Nat
  fees : Nat
  deriving DecidableEq

def Funds.total (s : Funds) := s.wallet + s.escrow + s.destination + s.fees

-- An entitlement exists even when no transaction has been submitted.
def due (s : Funds) := s.escrow

structure Request where
  entry : Nat
  owner : Nat
  signer : Nat
  source : Nat
  destination : Nat
  amount : Nat

structure Result where
  funds : Funds
  status : Nat
  fee : Nat
  deriving DecidableEq

def rejected (s : Funds) : Result := ⟨s, 2, 0⟩

def charge (s : Funds) : Funds :=
  {s with wallet := s.wallet - 1, fees := s.fees + 1}

def credit (s : Funds) : Funds :=
  {s with wallet := s.wallet + due s, escrow := 0}

def move (s : Funds) : Funds :=
  {charge s with escrow := 0, destination := due s}

def accepts (code : List Nat) (amount : Nat) : Bool :=
  match code with
  | 1 :: 2 :: 3 :: sizes => sizes.contains amount
  | _ => false

def execute (code target : List Nat) (s : Funds) (q : Request) : Result :=
  match code with
  | 1 :: 2 :: 3 :: sizes =>
    if q.signer ≠ q.owner ∨ q.source = 0 then rejected s
    else if q.entry = 2 ∧ q.destination = 0 ∧ q.amount > 0 ∧ s.wallet > 0 then
      if sizes.contains q.amount ∧ s.escrow = 0 ∧ s.wallet > q.amount then
        ⟨{charge s with wallet := s.wallet - 1 - q.amount, escrow := q.amount}, 0, 1⟩
      else ⟨charge s, 1, 1⟩
    else if q.entry = 3 ∧ q.destination = 0 ∧ q.amount = 0 ∧ due s > 0 then
      ⟨credit s, 0, 0⟩
    else if q.entry = 4 ∧ q.destination ≠ 0 ∧ q.destination ≠ q.source ∧
        q.amount = 0 ∧ s.wallet > 0 then
      if s.escrow > 0 ∧ s.destination = 0 ∧ accepts target (due s) then
        ⟨move s, 0, 1⟩
      else ⟨charge s, 1, 1⟩
    else rejected s
  | _ => rejected s

def openRequest (who addr n : Nat) : Request := ⟨2, who, who, addr, 0, n⟩
def exitRequest (who addr : Nat) : Request := ⟨3, who, who, addr, 0, 0⟩

structure Certified (p : Program) (code : List Nat) : Prop where
  exactBytes : compile p = code
  allowed : supported p = true
  usable : ∃ n, n > 0 ∧ p.amounts.contains n = true
  accounting : ∀ target s q, let r := execute code target s q
    r.funds.total = s.total ∧ r.funds.fees = s.fees + r.fee
  authority : ∀ target s q, q.signer ≠ q.owner → execute code target s q = rejected s
  rollback : ∀ target s q, (execute code target s q).status = 1 →
    execute code target s q = ⟨charge s, 1, 1⟩
  reachable : ∀ who addr n cash fees, addr ≠ 0 → n > 0 → p.amounts.contains n = true → cash > n →
    execute code [] ⟨cash, 0, 0, fees⟩ (openRequest who addr n) =
      ⟨⟨cash - 1 - n, n, 0, fees + 1⟩, 0, 1⟩
  exit : ∀ s who addr, addr ≠ 0 → due s > 0 →
    execute code [] s (exitRequest who addr) = ⟨credit s, 0, 0⟩
  consent : ∀ target s q, (execute code target s q).funds.destination ≠ s.destination →
    q.entry = 4 ∧ q.owner = q.signer ∧ q.destination ≠ 0 ∧ q.destination ≠ q.source ∧
    s.destination = 0 ∧ due s > 0 ∧ accepts target (due s) = true ∧
    (execute code target s q).funds = move s ∧
    (execute code target (move s) q).status ≠ 0
  migrate : ∀ target s who src dst, src ≠ 0 → dst ≠ 0 → dst ≠ src →
    s.wallet > 0 → s.escrow > 0 → s.destination = 0 → accepts target (due s) = true →
    execute code target s ⟨4, who, who, src, dst, 0⟩ = ⟨move s, 0, 1⟩

theorem certify (p : Program) (code : List Nat)
    (ok : supported p = true) (link : compile p = code) : Certified p code := by
  refine ⟨link, ok, ?_, ?_, ?_, ?_, ?_, ?_, ?_, ?_⟩
  all_goals
    subst code
    obtain ⟨a, b, c, sizes⟩ := p
    simp [supported] at ok
    obtain ⟨⟨⟨⟨⟨rfl, rfl⟩, rfl⟩, ne⟩, _⟩, ordered⟩ := ok
  · cases sizes with
    | nil => contradiction
    | cons n ns =>
      simp [ascending] at ordered
      exact ⟨n, ordered.1.1, by simp [List.contains, List.elem]⟩
  · intro target s q
    simp only [execute, compile]
    (repeat' first | split) <;> simp [rejected, Funds.total, credit, move, charge, due] <;> omega
  · intro target s q denied
    simp [execute, compile, denied]
  · intro target s q
    simp only [execute, compile]
    (repeat' first | split) <;> simp [rejected]
  · intro who addr n cash fees addrOk pos mem paid
    have funds : cash > 0 := by omega
    change sizes.contains n = true at mem
    simp [execute, compile, openRequest, addrOk, pos, funds, mem, paid, charge]
  · intro s who addr addrOk pos
    simp [execute, compile, exitRequest, addrOk, pos]
  · intro target s q
    simp only [execute, compile]
    (repeat' first | split) <;> simp_all [rejected, charge, credit, move, due]
  · intro target s who src dst srcOk dstOk distinct cash owed empty accepted
    simp [execute, compile, srcOk, dstOk, distinct, cash, owed, empty, accepted]

end Soleana.Vault
