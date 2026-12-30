use {
    agave_feature_set as features,
    agave_snapshots::snapshot_config::SnapshotConfig,
    agave_votor_messages::consensus_message::BlockId,
    serde_json::json,
    solana_accounts_db::accounts_db::ACCOUNTS_DB_CONFIG_FOR_TESTING,
    solana_epoch_schedule::EpochSchedule,
    solana_genesis_config::GenesisConfig,
    solana_hash::Hash,
    solana_leader_schedule::SlotLeader,
    solana_pubkey::Pubkey,
    solana_runtime::{
        bank::Bank,
        genesis_utils::create_genesis_config_with_tower_leader,
        runtime_config::RuntimeConfig,
        snapshot_bank_utils::{bank_from_snapshot_archives, bank_to_full_snapshot_archive},
        snapshot_utils::create_tmp_accounts_dir_for_tests,
    },
    solana_signer::Signer,
    std::{sync::Arc, time::Duration},
};

const EPOCH: u64 = 32;
const SLOT_NS: u128 = 200_000_000;
const MINT: u64 = 1_000_000_000;
const INACTIVE: [Pubkey; 5] = [
    features::alpenglow::ID,
    features::raise_block_limits_to_100m::ID,
    features::reduce_slot_time_to_350ms::ID,
    features::reduce_slot_time_to_300ms::ID,
    features::reduce_slot_time_to_250ms::ID,
];

fn check_bank(bank: &Bank) {
    let slot = bank.slot();
    assert_eq!(bank.epoch(), slot / EPOCH);
    assert_eq!(bank.epoch_schedule().get_first_slot_in_epoch(1), EPOCH);
    assert_eq!(bank.ns_per_slot, SLOT_NS);
    assert_eq!(bank.ticks_per_slot(), 64);
    assert_eq!(bank.hashes_per_tick(), Some(31_250));
    assert_eq!(bank.feature_set.inactive().len(), INACTIVE.len());
    for id in INACTIVE {
        assert!(
            bank.feature_set.inactive().contains(&id),
            "{id} at slot {slot}"
        );
    }
    assert!(bank.feature_set.active().values().all(|&s| s == 0));
    assert_eq!(
        bank.feature_set
            .activated_slot(&features::reduce_slot_time_to_200ms::ID),
        Some(0)
    );

    // The gate activates at genesis. Its resource limits take effect one epoch later.
    let (account_cost, block_cost, data_size, entry_bytes, shreds) = if slot < EPOCH {
        (24_000_000, 60_000_000, 100_000_000, 10_485_760, 32_768)
    } else {
        (12_000_000, 30_000_000, 50_000_000, 5_242_880, 16_384)
    };
    let limits = bank.read_cost_tracker().unwrap().get_limits();
    assert_eq!(limits.account_cost, account_cost);
    assert_eq!(limits.block_cost, block_cost);
    assert_eq!(limits.allocated_data_size, data_size);
    assert_eq!(bank.max_entry_bytes_per_slot(), entry_bytes);
    assert_eq!(bank.max_data_shreds_per_slot(), shreds);
    assert_eq!(bank.max_code_shreds_per_slot(), shreds);
    for s in [0, EPOCH - 1, EPOCH, slot] {
        let shreds = if s < EPOCH { 32_768 } else { 16_384 };
        assert_eq!(bank.ns_per_slot_at_slot(s), SLOT_NS);
        assert_eq!(bank.max_data_shreds_per_slot_for_slot(s), shreds);
        assert_eq!(bank.max_code_shreds_per_slot_for_slot(s), shreds);
    }
}

fn check_snapshot(bank: &Bank, genesis: &GenesisConfig) {
    let banks = tempfile::tempdir().unwrap();
    let full = tempfile::tempdir().unwrap();
    let incremental = tempfile::tempdir().unwrap();
    let config = SnapshotConfig {
        bank_snapshots_dir: banks.path().to_owned(),
        full_snapshot_archives_dir: full.path().to_owned(),
        incremental_snapshot_archives_dir: incremental.path().to_owned(),
        use_direct_io: false,
        use_registered_io_uring_buffers: false,
        ..SnapshotConfig::default()
    };
    let archive = bank_to_full_snapshot_archive(&config, bank).unwrap();
    let (_tempdir, accounts) = create_tmp_accounts_dir_for_tests();
    let restored = bank_from_snapshot_archives(
        &[accounts],
        &archive,
        None,
        &config,
        genesis,
        &RuntimeConfig::default(),
        None,
        Some(*bank.leader()),
        None,
        false,
        ACCOUNTS_DB_CONFIG_FOR_TESTING,
        None,
        Arc::default(),
    )
    .unwrap();
    assert_eq!(restored.slot(), bank.slot());
    assert_eq!(restored.hash(), bank.hash());
    check_bank(&restored);
}

#[test]
fn timing_and_recovery() {
    let info =
        create_genesis_config_with_tower_leader(MINT, &Pubkey::new_from_array([17; 32]), MINT);
    let mut genesis = info.genesis_config;
    genesis.creation_time = 1_800_000_000;
    genesis.epoch_schedule = EpochSchedule::custom(EPOCH, EPOCH, false);
    genesis.ticks_per_slot = 64;
    genesis.poh_config.target_tick_duration = Duration::from_nanos(3_125_000);
    genesis.poh_config.hashes_per_tick = Some(31_250);
    for id in INACTIVE {
        genesis.accounts.remove(&id);
    }
    assert_eq!(genesis.ns_per_slot(), SLOT_NS);
    let (mut bank, forks) = Bank::new_with_bank_forks_for_tests(&genesis);
    let recipient = Pubkey::new_from_array([19; 32]);
    let mut hashes = Vec::new();
    for slot in 0..=EPOCH + 1 {
        if slot > 0 {
            bank = Bank::new_from_parent_with_bank_forks(&forks, bank, SlotLeader::default(), slot);
        }
        check_bank(&bank);
        bank.transfer(1_000_000, &info.mint_keypair, &recipient)
            .unwrap();
        let sent = (slot + 1) * 1_000_000;
        assert_eq!(bank.get_balance(&recipient), sent);
        assert_eq!(bank.get_balance(&info.mint_keypair.pubkey()), MINT - sent);
        let hash = Hash::from([u8::try_from(slot + 1).unwrap(); 32]);
        for _ in 0..64 {
            bank.register_tick_for_test(&hash);
        }
        assert!(bank.is_complete());
        bank.set_block_id(Some(BlockId::from(hash)));
        bank.freeze();
        hashes.push(bank.hash().to_string());
        if slot == EPOCH - 1 || slot == EPOCH {
            check_snapshot(&bank, &genesis);
        }
    }
    println!(
        "SOLEANA {}",
        json!({"genesis": genesis.hash().to_string(), "banks": hashes})
    );
}
