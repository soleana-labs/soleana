prelude
import Init.Omega
import Init.Data.List.Basic
import Init.Data.Option.Basic
import Soleana.Counter

namespace Soleana.Offline
set_option autoImplicit false

structure Header where
  slot : Nat
  prevSlot : Nat
  parent : Nat
  before : Nat
  after : Nat

structure Account where
  key : Nat
  kind : Nat
  owner : Nat
  value : Nat

abbrev View := List Account

structure Row where
  kind : Nat
  src : Nat
  dst : Nat
  amount : Nat
  owner : Nat
  signer : Nat
  nonce : Nat
  signature : Nat
  code : Nat
  fee : Nat

def program := 0xa93b4585c23a40828b1d7d352c7bc708662a55b4a8651e217dbdbdd780e521f2
def allocation := 40470646359330378771993092409378629727813027559019517629448341279363489118680

def initial : View := [
  ⟨0, 1, 0, 5⟩, ⟨1, 1, 0x8a88e3dd7409f195fd52db2d3cba5d72ca6709bf1d94121bf3748801b40f6f5c, 1000000⟩,
  ⟨2, 2, program, 254⟩, ⟨3, 3, program, 1⟩, ⟨4, 4, allocation, 100⟩,
  ⟨5, 1, 0x8139770ea87d175f56a35466c34c7ecccb8d8a91b4ee37a25df60f5b8fc9b394, 100⟩,
  ⟨6, 1, 0xed4928c628d1c2c6eae90338905995612959273a5c63f93636c14614ac8737d1, 25⟩]

def get (s : View) (k : Nat) : Account :=
  match s with
  | [] => ⟨k, 0, 0, 0⟩
  | a :: rest => if a.key == k then a else get rest k

def tokens : View → Nat
  | [] => 0
  | a :: rest => (if a.kind == 1 then a.value else 0) + tokens rest

def write (s : View) (src dst : Account) : View :=
  s.map fun a =>
    if a.key == 0 then {a with value := a.value + 1}
    else if a.key == src.key then src
    else if a.key == dst.key then dst
    else a

def authorized (s : View) (r : Row) : Bool :=
  let a := get s r.src
  a.kind == 1 && a.owner != 0 && a.owner == r.signer && a.value > 0 &&
    r.fee == 1 && r.src != r.dst && (get s 0).kind == 1

def transferable (s : View) (r : Row) : Bool :=
  authorized s r && r.amount > 0 && r.owner == 0 && r.dst != 0 && (get s r.dst).kind == 1

def principal (balance amount : Nat) : Nat := if amount < balance then amount else 0

theorem settlement (balance amount receiver fees : Nat) (funded : 0 < balance) :
    let paid := principal balance amount
    balance - 1 - paid + (receiver + paid) + (fees + 1) = balance + receiver + fees := by
  simp only [principal]
  split <;> omega

def payment (s : View) (r : Row) : View :=
  let a := get s r.src
  let b := get s r.dst
  let p := principal a.value r.amount
  write s {a with value := a.value - 1 - p} {b with value := b.value + p}

def status (s : View) (r : Row) : Nat :=
  if r.amount < (get s r.src).value then 0 else 1

def step (s : View) (r : Row) : Option View :=
  if r.kind == 0 then
    if transferable s r && r.code == status s r then some (payment s r) else none
  else if authorized s r then
    let a := get s r.src
    let b := get s r.dst
    let charged := {a with value := a.value - 1}
    match r.kind with
    | 1 =>
      if r.dst ≥ 7 && b.kind == 0 && r.owner != 0 && r.amount > 0 &&
          r.amount < a.value && r.code == 0 then
        some (write s {charged with value := charged.value - r.amount} ⟨r.dst, 1, r.owner, r.amount⟩)
      else none
    | 2 =>
      if r.src ≥ 7 && r.dst != 0 && b.kind == 1 && a.owner == b.owner &&
          r.amount == 0 && r.owner == 0 && r.code == 0 then
        some (write s ⟨r.src, 0, 0, 0⟩ {b with value := b.value + charged.value})
      else none
    | 3 =>
      let approval := get s 3
      let (value, code) := Counter.increment b.value
      if r.dst == 2 && b.kind == 2 && b.owner == program && r.owner == 0 &&
          r.amount == 1 && approval.kind == 3 && approval.owner == program &&
          approval.value == 1 && r.code == code then
        some (write s charged {b with value := value})
      else none
    | _ => none
  else none

-- A producer can apply this rule without reducing the other instruction branches.
theorem transfer (s : View) (r : Row) (u : View)
    (kind : r.kind = 0) (ok : transferable s r = true)
    (receipt : status s r = r.code) (writes : payment s r = u) :
    step s r = some u := by
  simp [step, kind, ok, receipt, writes]

def run : View → List Row → Option View
  | s, [] => some s
  | s, r :: rs => (step s r).bind fun n => run n rs

theorem compose (s : View) (r : Row) (n : View) (rs : List Row) (u : View)
    (head : step s r = some n) (tail : run n rs = some u) : run s (r :: rs) = some u := by
  simp [run, head, tail]

def unique : List Row → Bool
  | [] | [_] => true
  | [a, b] => a.signer != b.signer || a.nonce != b.nonce
  | _ => false

def permitted (h : Header) (s : View) (rs : List Row) (u : View) : Bool :=
  h.slot == h.prevSlot + 1 && h.parent != 0 && h.before != 0 && h.after != 0 &&
  unique rs && tokens s == tokens u && (get u 0).value == (get s 0).value + rs.length

def bootstrap (h : Header) : Bool :=
  h.slot == 0 && h.prevSlot == 0 && h.parent == 0 && h.before == 0 && h.after != 0

inductive Valid : Header → View → List Row → View → Prop where
  | genesis (h : Header) (ok : bootstrap h = true) : Valid h [] [] initial
  | next (h : Header) (s : View) (rs : List Row) (u : View)
      (ok : permitted h s rs u = true) (trace : run s rs = some u) : Valid h s rs u

theorem Valid.accounting {h : Header} {s u : View} {rs : List Row}
    (valid : Valid h s rs u) (later : h.slot ≠ 0) :
    tokens s = tokens u ∧ (get u 0).value = (get s 0).value + rs.length := by
  cases valid with
  | genesis ok => simp [bootstrap, later] at ok
  | next _ _ _ ok _ =>
    simp [permitted] at ok
    exact ⟨ok.1.2, ok.2⟩

end Soleana.Offline
