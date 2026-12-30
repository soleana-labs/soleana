import Soleana

set_option autoImplicit false
namespace Soleana.Protocol

structure Header where
  chain : Nat
  rules : Nat
  program : Nat
  slot : Nat
  parentSlot : Nat
  parent : Nat
  before : Nat
  after : Nat

structure Message where
  kind : Nat
  signer : Nat
  nonce : Nat
  source : Nat
  target : Nat
  amount : Nat

structure Row where
  msg : Message
  code : Nat
  fee : Nat
  signature : Nat

structure Choices where
  a : Nat
  b : Nat

structure Stake where
  second : Nat
  live : Choices
  pending : Choices

structure Ledger where
  coins : State
  stake : Stake

structure Schedule where
  firstKey : Nat
  firstWeight : Nat
  secondKey : Nat
  secondWeight : Nat

structure Opening where
  ledger : Ledger
  schedule : Schedule

-- The fixed public keys are the big-endian Ed25519 verification keys of the test allocation.
def payer : Nat → Nat
  | 0 => 62661036972089873194988114229977232981811067054527611535751773680930539925340
  | 1 => 58449889452932177999902662096814260659848332164030469170284519647491337597844
  | 2 => 107327406362185050093384615227644817185084895674039226969770273319063799674833
  | _ => 0

def holderA := 91628109653329269446615640518334049285888367141089099501821708681845268987516
def holderB := 49970167897498690316703199951227508708847216650957811296138212590062270438385
def operator := 62658360002158406412394351439084034809154993927565034872715236844521913622295

def genesis : Ledger := ⟨⟨1000000, 100, 25, 5⟩, ⟨0, ⟨1, 0⟩, ⟨1, 0⟩⟩⟩

def Stake.weight (s : Stake) (index : Nat) : Nat :=
  if index == 1 || (index == 2 && s.second != 0) then
    (if s.live.a == index then 60 else 0) + (if s.live.b == index then 40 else 0)
  else 0

def Stake.free (s : Stake) : Nat :=
  let idle := fun x => x != 1 && (x != 2 || s.second == 0)
  (if idle s.live.a then 60 else 0) + (if idle s.live.b then 40 else 0)

theorem Stake.fixedSupply (s : Stake) : s.weight 1 + s.weight 2 + s.free = 100 := by
  by_cases registered : s.second = 0 <;> simp [free, weight, registered]
  all_goals repeat' first | omega | split

def Stake.schedule (s : Stake) : Schedule :=
  let x := s.weight 1
  let y := s.weight 2
  if y > x then ⟨s.second, y, operator, x⟩ else ⟨operator, x, s.second, y⟩

def opening (s : Ledger) : Opening := ⟨s, s.stake.schedule⟩

def boundary (slot : Nat) (s : Stake) : Stake :=
  if slot % 32 == 0 then { s with live := s.pending } else s

def edit (s : Stake) (m : Message) : Option Stake :=
  match m.kind with
  | 0 => some s
  | 1 =>
    if s.second == 0 && m.signer != 0 && m.signer != operator &&
        m.source == 0 && m.target == 0 && m.amount == 0 then
      some { s with second := m.signer }
    else none
  | 2 =>
    if m.amount != 0 || m.target > 2 || (m.target == 2 && s.second == 0) then none
    else if m.source == 0 && m.signer == holderA then
      some { s with pending := { s.pending with a := m.target } }
    else if m.source == 1 && m.signer == holderB then
      some { s with pending := { s.pending with b := m.target } }
    else none
  | _ => none

def pay (s : State) (r : Row) : Option State :=
  let m := r.msg
  if m.kind == 0 then
    if m.signer != payer m.source || r.fee != 1 then none
    else
      match execute s ⟨m.source, m.target, m.amount⟩ with
      | some (n, code) => if r.code == code then some n else none
      | none => none
  else if r.fee == 0 && r.code == 0 then some s else none

def effects : Ledger → List Row → Option Ledger
  | s, [] => some s
  | s, r :: rs => do
    let stake ← edit s.stake r.msg
    let coins ← pay s.coins r
    effects ⟨coins, stake⟩ rs

def unique : List Row → Bool
  | [] => true
  | r :: rs =>
    !(rs.any fun t => t.msg.signer == r.msg.signer && t.msg.nonce == r.msg.nonce) && unique rs

def Header.pinned (h : Header) : Bool :=
  h.chain == 1 && h.rules == 2 && h.program == 1 && h.before != 0 && h.after != 0

def Header.start (h : Header) : Bool :=
  h.pinned && h.slot == 0 && h.parentSlot == 0 && h.parent == 0 && h.before == h.after

def allowed (h : Header) (rows : List Row) : Bool :=
  h.pinned && h.parent != 0 && h.slot == h.parentSlot + 1 && rows.length ≤ 8 && unique rows

def beginSlot (slot : Nat) (s : Ledger) : Ledger := {s with stake := boundary slot s.stake}

-- Hashes and verified signer identities are inputs. The kernel checks their use in execution.
inductive Valid : Header → Opening → List Row → Opening → Prop where
  | start (h : Header) (ok : h.start = true) : Valid h (opening genesis) [] (opening genesis)
  | next (h : Header) (s : Ledger) (rows : List Row) (u : Ledger)
      (ok : allowed h rows = true)
      (trace : effects (beginSlot h.slot s) rows = some u) :
      Valid h (opening s) rows (opening u)

theorem paid {s n : State} {r : Row} (ok : pay s r = some n) :
    n.total = s.total ∧ n.fees = s.fees + r.fee := by
  simp only [pay] at ok
  split at ok
  · split at ok
    · contradiction
    · rename_i guard
      split at ok
      · rename_i next code eq
        split at ok
        · cases ok
          have fee : r.fee = 1 := by simp at guard; exact guard.2
          rw [fee]
          exact conserved eq
        · contradiction
      · contradiction
  · split at ok
    · rename_i guard
      cases ok
      simp at guard
      simp [guard.1]
    · contradiction

def voting : Stake → List Row → Option Stake
  | s, [] => some s
  | s, r :: rs => (edit s r.msg).bind fun next => voting next rs

def fees : List Row → Nat
  | [] => 0
  | r :: rs => r.fee + fees rs

theorem accounting {s u : Ledger} {rows : List Row} (ok : effects s rows = some u) :
    u.coins.total = s.coins.total ∧ u.coins.fees = s.coins.fees + fees rows ∧
    voting s.stake rows = some u.stake := by
  induction rows generalizing s with
  | nil => simp [effects] at ok; subst u; simp [voting, fees]
  | cons r rs ih =>
    cases he : edit s.stake r.msg with
    | none => simp [effects, he] at ok
    | some stake =>
      cases hp : pay s.coins r with
      | none => simp [effects, he, hp] at ok
      | some coins =>
        simp [effects, he, hp] at ok
        obtain ⟨total, charged, votes⟩ := ih ok
        obtain ⟨t, f⟩ := paid hp
        exact ⟨total.trans t, by rw [charged, f, Nat.add_assoc, fees], by simp [voting, he, votes]⟩

def governance (rows : List Row) : List Message :=
  (rows.map Row.msg).filter fun m => m.kind != 0

theorem voteProjection (s : Stake) (rows : List Row) :
    voting s rows = (governance rows).foldlM edit s := by
  induction rows generalizing s with
  | nil => rfl
  | cons r rs ih =>
    by_cases transfer : r.msg.kind = 0
    · simp [governance, voting, edit, transfer, ih]
    · simp [governance, voting, transfer, ih]

theorem delegation {s u : Stake} {m : Message} (kind : m.kind = 2)
    (ok : edit s m = some u) :
    u.live = s.live ∧ u.second = s.second ∧
    ((m.signer = holderA ∧ m.source = 0 ∧ u.pending = ⟨m.target, s.pending.b⟩) ∨
     (m.signer = holderB ∧ m.source = 1 ∧ u.pending = ⟨s.pending.a, m.target⟩)) := by
  simp [edit, kind] at ok
  have eq := ok.2
  split at eq
  · rename_i guard
    cases eq
    exact ⟨rfl, rfl, .inl ⟨guard.2, guard.1, rfl⟩⟩
  · split at eq
    · rename_i guard
      cases eq
      exact ⟨rfl, rfl, .inr ⟨guard.2, guard.1, rfl⟩⟩
    · contradiction

theorem activation (slot : Nat) (s : Stake) :
    (boundary slot s).live = if slot % 32 = 0 then s.pending else s.live := by
  simp [boundary]; split <;> rfl

theorem transferAuthority {s n : State} {r : Row} (transfer : r.msg.kind = 0)
    (ok : pay s r = some n) : r.msg.signer = payer r.msg.source ∧ r.fee = 1 := by
  unfold pay at ok
  simp only [transfer, beq_self_eq_true, ↓reduceIte] at ok
  split at ok
  · contradiction
  · rename_i guard
    simpa using guard

theorem registry {s u : Stake} {m : Message} (ok : edit s m = some u) :
    u.live = s.live ∧ (u.second = s.second ∨
      (s.second = 0 ∧ u.second = m.signer ∧ m.signer ≠ operator ∧ m.signer ≠ 0)) := by
  unfold edit at ok
  split at ok
  · cases ok; exact ⟨rfl, .inl rfl⟩
  · split at ok
    · rename_i guard
      cases ok
      simp at guard
      exact ⟨rfl, .inr ⟨guard.1.1.1.1.1, rfl, guard.1.1.1.2, guard.1.1.1.1.2⟩⟩
    · contradiction
  · split at ok
    · contradiction
    · split at ok
      · cases ok; exact ⟨rfl, .inl rfl⟩
      · split at ok
        · cases ok; exact ⟨rfl, .inl rfl⟩
        · contradiction
  · contradiction

theorem supported {s u : Stake} {m : Message} (ok : edit s m = some u) :
    m.kind = 0 ∨ m.kind = 1 ∨ m.kind = 2 := by
  unfold edit at ok
  split at ok <;> first | contradiction | simp_all

theorem distinct {s u : Stake} {rows : List Row} (initial : s.second ≠ operator)
    (ok : voting s rows = some u) : u.second ≠ operator := by
  induction rows generalizing s with
  | nil => cases ok; exact initial
  | cons r rs ih =>
    cases he : edit s r.msg with
    | none => simp [voting, he] at ok
    | some next =>
      simp [voting, he] at ok
      apply ih _ ok
      rcases (registry he).2 with same | ⟨_, eq, ne, _⟩
      · exact same ▸ initial
      · exact eq ▸ ne

def Schedule.votes (s : Schedule) (key : Nat) : Nat :=
  if key = s.firstKey then s.firstWeight
  else if key = s.secondKey then s.secondWeight else 0

def Schedule.leader (s : Schedule) (ticket : Nat) : Option Nat :=
  if ticket < s.firstWeight then some s.firstKey
  else if ticket < s.firstWeight + s.secondWeight then some s.secondKey else none

theorem leaderWeights (s : Schedule) (different : s.firstKey ≠ s.secondKey) :
    s.votes s.firstKey = s.firstWeight ∧ s.votes s.secondKey = s.secondWeight ∧
    (∀ t, s.leader t = some s.firstKey ↔ t < s.firstWeight) ∧
    (∀ t, s.leader t = some s.secondKey ↔ s.firstWeight ≤ t ∧ t < s.firstWeight + s.secondWeight) := by
  refine ⟨by simp [Schedule.votes], by simp [Schedule.votes, Ne.symm different], ?_, ?_⟩
  all_goals
    intro t
    unfold Schedule.leader
    split
    · simp_all <;> omega
    · split <;> simp_all <;> omega

theorem Valid.invariants {h : Header} {pre post : Opening} {rows : List Row}
    (ok : Valid h pre rows post) :
    post.ledger.coins.total = pre.ledger.coins.total ∧
    post.ledger.coins.fees = pre.ledger.coins.fees + fees rows ∧
    (governance rows).foldlM edit (boundary h.slot pre.ledger.stake) = some post.ledger.stake ∧
    post.schedule = post.ledger.stake.schedule := by
  cases ok with
  | start start =>
    have slot : h.slot = 0 := by simp [Header.start] at start; exact start.1.1.1.2
    rw [slot]
    exact ⟨rfl, rfl, rfl, rfl⟩
  | next _ _ _ _ trace =>
    obtain ⟨t, f, v⟩ := accounting trace
    rw [voteProjection] at v
    exact ⟨t, f, v, rfl⟩

theorem independentBalances {h k : Header} {a b x y : Opening} {rs ts : List Row}
    (left : Valid h a rs x) (right : Valid k b ts y)
    (slot : h.slot = k.slot) (stake : a.ledger.stake = b.ledger.stake)
    (changes : governance rs = governance ts) :
    x.ledger.stake = y.ledger.stake ∧ x.schedule = y.schedule := by
  obtain ⟨_, _, l, lx⟩ := left.invariants
  obtain ⟨_, _, r, ry⟩ := right.invariants
  rw [slot, stake, changes, r] at l
  have eq := (Option.some.inj l).symm
  exact ⟨eq, by rw [lx, ry, eq]⟩

theorem Valid.identities {h : Header} {a b : Opening} {rows : List Row}
    (valid : Valid h a rows b) (distinctBefore : a.ledger.stake.second ≠ operator) :
    b.ledger.stake.second ≠ operator ∧ b.schedule.firstKey ≠ b.schedule.secondKey := by
  obtain ⟨_, _, run, ranked⟩ := valid.invariants
  rw [← voteProjection] at run
  have before : (boundary h.slot a.ledger.stake).second ≠ operator := by
    unfold boundary; split <;> exact distinctBefore
  have ne := distinct before run
  refine ⟨ne, ?_⟩
  rw [ranked]
  simp only [Stake.schedule]
  split
  · exact ne
  · exact Ne.symm ne

end Soleana.Protocol
