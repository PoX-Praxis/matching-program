# 受入項目 → 自動テスト 対応表（指示書48 G-3）

更新: 2026-09-27（45C 時点）
対象: `PoX_テスト項目一覧.md` の **実装側 66 項目**（1〜19, 26, 31〜37, 39〜44, 46〜50, 63, 68〜75, 76〜85, 88〜90, 93〜98）と、実機テスト由来の項目（99〜117）。

## 区分の凡例

| 区分 | 意味 |
|---|---|
| **新規23**（46） | 指示書46 §4（PR #105）で `tests/test_acceptance_items.py` に追加した 23 件。うち **16 件が 66 項目**（19 項目分）、**7 件が実機テスト1 由来**（99, 101, 107, 108, 108-a〜c） |
| **48** | 指示書48 で追加（PR #107・#108） |
| **49** | 指示書49 で追加 |
| **45A** | 指示書45 A群で追加 |
| **45B** | 指示書45B（`redaction.recorded`）で追加 |
| **45C** | 指示書45C（境界・削除手順・審議の引き継ぎ）で追加 |
| **45A 追補2** | 見送り後の再申請で追加（再申請は可・発注者の決定 2026-09-27） |
| **既存** | 指示書41〜44 の実装時からあるテスト |
| **未実装** | 実装が無いのでテストも無い（理由を記載） |

テストファイル略記: `acc`=test_acceptance_items, `rights`=test_action_rights, `part`=test_project_participation, `gov`=test_governance_ledger, `flow`=test_talks_flow, `clo`=test_talk_closure, `hier`=test_talk_hierarchy, `http`=test_intent_flow_http, `mem`=test_member_ledger, `agr`=test_agreement, `vis`=test_community_visibility, `intake`=test_community_intake, `dorm`=test_dormancy, `hyg`=test_ledger_hygiene, `red`=test_redaction, `traj`=test_trajectory, `leave`=test_leave

## 1. 台帳・合意

| 項目 | テスト | 区分 |
|---|---|---|
| 1 | `acc::test_t001_subject_created_on_community` | 新規23 |
| 2 | `mem::test_create_emits_founder_joined`（ジェネシス member.joined のフォールバック読み）。**遡及書き換えが無いことの直接テストは無い**（部分） | 既存 |
| 3 | `mem::test_request_join_not_in_ledger_then_approve_emits`, `mem::test_leave_emits_member_left_and_derivation` | 既存 |
| 4, 5 | `acc::test_t004_t005_purpose_and_launched_fields`, `gov::test_purpose_agreed_payload_shape` | 新規23＋既存 |
| 6 | `gov::test_intent_launched_and_participant_and_completed_payloads`, `gov::test_participant_kind_validated` | 既存 |
| 7, 10 | `gov::test_intent_launched_and_participant_and_completed_payloads` | 既存 |
| 8, 9 | `acc::test_t008_t009_old_intent_events_not_written` | 新規23 |
| 11 | `acc::test_t011_t080_no_ledger_update_or_delete_routes` | 48 |
| 12 | `acc::test_t012_decision_ignores_later_members`, `agr::test_later_joiners_do_not_change_outcome`, `gov::test_later_members_do_not_change_recomputation` | 新規23＋既存 |
| 13 | `acc::test_t013_decision_ignores_current_time` | 新規23 |
| 14 | `acc::test_t014_ruleset_version_frozen_at_talk_creation` | 48 |

## 2. トークの階層と一覧

| 項目 | テスト | 区分 |
|---|---|---|
| 15 | `flow::test_proposal_talk_agrees_and_writes_purpose` | 既存 |
| 16 | `flow::test_public_talks_named_to_third_party` | 既存 |
| 17 | `flow::test_proposal_talk_agrees_and_writes_purpose` ＋ `hier::test_project_origin_and_execution_talk` | 既存 |
| 18, 19 | `hier::test_project_origin_and_execution_talk` | 既存 |
| 26 | `rights::test_t108o_only_participant_can_post_to_project`（実行トークへの投稿が同じ posts で動く） | 48 |

## 3. 状態と閉鎖

| 項目 | テスト | 区分 |
|---|---|---|
| 31 | `acc::test_t031_agreed_proposal_post_returns_409`, `clo::test_closed_proposal_rejects_post_and_vote` | 新規23＋既存 |
| 32 | `acc::test_t032_completed_project_rejects_post_409` | 48 |
| 33 | `acc::test_t033_dormant_proposal_allows_post` | 新規23→49 で修正 |
| 34 | `clo::test_open_proposal_allows_post_and_vote` | 既存 |
| 35 | 35-a〜35-d に分割（下記） | 49 |
| 35-a | `dorm::test_t035a_dormant_after_threshold` | 49 |
| 35-b | `dorm::test_t035b_dormancy_writes_no_ledger_event` | 49 |
| 35-c | `dorm::test_t035c_dormant_talk_stays_public` | 49 |
| 35-d | `dorm::test_t035d_no_dormancy_on_admission_join_complete` | 45C |
| 36 | 36-a・36-b に分割（下記） | 49 |
| 36-a | `dorm::test_t036a_post_revives_dormant_talk` | 49 |
| 36-b | `dorm::test_t036b_dormant_talk_accepts_post_and_vote` | 49 |
| （対象外） | `dorm::test_t049_project_and_chat_never_dormant` | 49 追補 |
| （票の変更） | `dorm::test_t049_vote_change_counts_as_activity` | 45C |
| （決定性） | `dorm::test_t049_agreement_ignores_clock` | 49 |

**`test_t033` の扱い（49 追補 §2）**: 指示書46 で入った旧 `test_t033_dormant_open_proposal_allows_post` は、名前に反して**審議中の提議への投稿しか確かめておらず、休眠を検証していなかった**（カバレッジの錯覚）。指示書49 で休眠そのものの検証を 35-a〜36-b として追加し、`test_t033` は「時刻を注入して実際に休眠にした提議へ投稿できる」ことを確かめる形に書き直した（36-b と同じ性質の確認として残している）。
| 37 | `acc::test_t037_closed_talks_are_not_deleted`, `acc::test_t099_completed_project_stays_in_list` | 48＋新規23 |

## 4. 可視性・プライバシー

| 項目 | テスト | 区分 |
|---|---|---|
| 39 | `flow::test_public_talks_named_to_third_party` | 既存 |
| 40 | `acc::test_t040_public_talk_content_same_for_all_viewers`（内容は全員同一。閲覧者で変わるのは行為の導線 4 項目のみ） | 48 |
| 41 | `acc::test_t041_admission_talk_404_to_third_party`, `clo::test_admission_talk_members_only` | 新規23＋既存 |
| 42 | `acc::test_t042_admission_talk_visible_to_members` | 48 |
| 43 | `acc::test_t043_chat_404_to_third_party`, `flow::test_chat_visible_only_to_members` | 新規23＋既存 |
| 44 | `acc::test_t044_pending_hidden_from_third_party`, `vis::test_pending_hidden_from_third_party` ほか | 新規23＋既存 |
| 46, 47 | `acc::test_t046_t047_no_talks_by_participant_or_search_route` | 48 |
| 48, 50 | `acc::test_t048_t050_no_raw_id_in_talk_view`, `rights::test_t114_no_raw_id_for_unnamed_accounts` | 新規23＋48 |
| 49 | `rights::test_t114_no_raw_id_for_unnamed_accounts`（表示名未設定は「表示名未設定のアカウント」） | 48 |

## 6. ダイアログと文言

| 項目 | テスト | 区分 |
|---|---|---|
| 63 | `acc::test_t063_no_window_prompt_in_templates` | 新規23 |

## 7. 下流（完了・実績）

| 項目 | テスト | 区分 |
|---|---|---|
| 68 | `gov::test_completed_downstream_reads_new_flow` | 既存 |
| 69 | `intake::test_completed_episodes_deterministic_rule`, `intake::test_mapper_detects_both_types`（部分: 選定規則のみ。生成〜合意〜実績表示の接続は指示書49） | 既存 |
| 70 | `gov::test_distribution_inputs_derivable_from_ledger`（部分） | 既存 |
| 71 | `http::test_old_flow_via_ledger_functions_still_reads` | 既存 |
| 72 | `http::test_old_intent_write_endpoints_are_frozen`, `acc::test_t080_old_intent_write_endpoints_frozen` | 既存＋新規23 |

## 8. 決定性・再現性

| 項目 | テスト | 区分 |
|---|---|---|
| 73 | `gov::test_agreement_recomputable_from_ledger_only` | 既存 |
| 74 | `acc::test_t074_basis_seq_unchanged_after_later_events` | 48 |
| 75 | `acc::test_t075_agreement_is_irreversible` | 48 |

## 9. 異常系・API 直叩き

| 項目 | テスト | 区分 |
|---|---|---|
| 76 | `acc::test_t076_direct_post_to_closed_409` | 新規23 |
| 77 | `acc::test_t077_admission_direct_404_unauth` | 新規23 |
| 78 | `acc::test_t043_chat_404_to_third_party` | 新規23 |
| 79 | `acc::test_t048_t050_no_raw_id_in_talk_view`, `rights::test_t114_no_raw_id_for_unnamed_accounts`（部分: 全エンドポイントの探索ではない。プロフィール・DM は表示名＋id 併記が仕様） | 新規23＋48 |
| 80 | `acc::test_t080_old_intent_write_endpoints_frozen`, `acc::test_t011_t080_no_ledger_update_or_delete_routes` | 新規23＋48 |

## 10. 指示書45

| 項目 | テスト | 区分 |
|---|---|---|
| 81 | `hyg::test_t081_admission_closed_after_decision`, `hyg::test_t081_dormant_admission_is_not_rejected`, `hyg::test_t081_decline_requires_dissent_and_membership` | 45A |
| 82 | `hyg::test_t082_decline_not_written_to_ledger` | 45A |
| 83 | `hyg::test_t083_admission_approval_writes_member_joined` | 45A |
| 84 | `hyg::test_t084_applicant_sees_only_own_outcome` | 45A |
| 85 | `hyg::test_t085_noindex_on_member_only_surfaces`, `hyg::test_t085_robots_txt_exists` | 45A |
| 86, 87 | 運用（キャッシュ・検索インデックス）。自動テストの対象外 | 運用 |
| 88 | `hyg::test_t088_approvals_work_without_keys` | 45A |
| 89, 90 | `hyg::test_t089_t090_documented`（`docs/ledger_limits.md`） | 45A |
| 91 | 確認報告（離脱の実装有無）。テストは既存 `mem::test_leave_emits_member_left_and_derivation` | 既存 |
| 92 | 運用（デプロイ版の同一性）。自動テストの対象外 | 運用 |
| 93 | `red::test_t093_recompute_matches_result_hash`, `red::test_t093_same_timestamp_posts_use_insertion_order` | 45B |
| 93-a | `red::test_t093a_legacy_agreement_not_flagged` | 45B→45C で境界を seq に |
| 93-b | `red::test_t093b_constant_placeholder_reproduces_result_hash` | 45C |
| 93-c | `red::test_t093c_boundary_unset_fails_fast` | 45C |
| 93-d（監査） | `red::test_t045c_audit_lists_mismatches_after_boundary` | 45C |
| （伏せ字の投稿禁止） | `red::test_t093d_placeholder_cannot_be_posted` | 45C |
| 94 | `red::test_t094_mismatch_is_detected_as_tampering` | 45B |
| 95 | `red::test_t095_redactions_chain` | 45B |
| 96 | `red::test_t096_redacted_text_not_in_ledger` | 45B |
| 97 | `red::test_t097_complainant_not_in_ledger` | 45B |
| 98 | `red::test_t098_removing_redaction_record_breaks_verification` | 45B |
| 118 | `hyg::test_t118_declined_applicant_can_reapply` | 45A 追補2 |
| 119 | `hyg::test_t119_self_view_shows_decline_and_reapply` | 45A 追補2 |
| 119-a | `hyg::test_t119a_reapply_starts_fresh_review` | 45C |
| 119-b | `hyg::test_t119b_no_reapply_affordance_for_member_or_pending` | 45C |
| 120 | `hyg::test_t120_reapply_is_normal_review_and_duplicate_409` | 45A 追補2 |
| 121 | `hyg::test_t121_decline_and_reapply_not_in_ledger` | 45A 追補2 |

## 12. 実機テスト由来（99〜117）

| 項目 | テスト | 区分 |
|---|---|---|
| 99 | `acc::test_t099_completed_project_stays_in_list` | 新規23 |
| 100 | `rights::test_g2_no_double_marker_and_achievement_empty_reason` | 48 |
| 101 | `acc::test_t101_button_terminology_no_mix` | 新規23 |
| 102 | `rights::test_g1_agree_on_proposal_detail` | 48 |
| 107 | `acc::test_t107_launch_members_only` | 新規23 |
| 108 | `acc::test_t108_external_individual_joins_project` | 新規23 |
| 108-a | `acc::test_t108a_community_joins_with_consent_ref`, `part::test_t108a_community_join_options_and_consent` | 新規23＋47 |
| 108-b | `acc::test_t108b_participation_denominator_is_participants_headcount`, `rights::test_t108b_denominator_is_basis_not_current_participants` | 新規23＋48 |
| 108-c | `acc::test_t108c_project_join_is_public`, `part::test_t108c_join_talk_is_public` | 新規23＋47 |
| 108-d〜j | `part::test_t108d_…` 〜 `part::test_t108j_…`（108-g は 108-r に合わせて訂正） | 47 |
| 108-k | `rights::test_t108k_launcher_gets_no_join_offer` | 48 |
| 108-l | `rights::test_t108l_participants_and_denominator_always_shown` | 48 |
| 108-m | `rights::test_t108m_no_community_join_on_own_project` | 48 |
| 108-n | `rights::test_t108n_unaffiliated_individual_note` | 48 |
| 108-o | `rights::test_t108o_only_participant_can_post_to_project` | 48 |
| 108-p | `rights::test_t108p_owning_member_can_offer_as_individual` | 48 |
| 108-r | `rights::test_t108r_offerer_not_in_denominator` | 48 |
| 108-s | `rights::test_t108s_participant_list_on_project_detail_after_join` | 48 |
| 109, 110 | `rights::test_g2_no_double_marker_and_achievement_empty_reason` | 48 |
| 111 | `rights::test_t111_participant_can_propose_complete`, `rights::test_t111_non_participant_has_no_complete_action` | 48 |
| 112 | `rights::test_t112_guest_no_join_offer_and_api_401` | 48 |
| 113 | `rights::test_t113_guest_post_to_proposal_401` | 48 |
| 113-a | `rights::test_t113a_nonmember_post_to_proposal_403` | 48 |
| 114 | `rights::test_t114_no_raw_id_for_unnamed_accounts` | 48 |
| 115 | `rights::test_t115_no_post_box_for_non_participant` | 48 |
| 116 | `rights::test_t116_guest_post_401` | 48 |
| 117 | `rights::test_t117_member_not_participant_cannot_post_403` | 48 |

103〜106 は人の確認項目（103: 収束案と票の表示、104: 出自リンク、105: 締め切りバナー、106: 名前の変更不可）で、自動テストの対象外。

## 軌跡（指示書50 v3・122〜144）

| 項目 | テスト |
|---|---|
| 122 | `traj::test_t122_version_tree` |
| 123 | `traj::test_t123_third_party_sees_text` |
| 124・125 | `traj::test_t124_t125_evidence_numbers_raw_owner_only` |
| 126 | `traj::test_t126_connection_shows_both_versions` |
| 127・128 | `traj::test_t127_t128_hidden_version` |
| 129 | `traj::test_t129_setbacks_not_on_trajectory` |
| 129-a | `traj::test_t129a_pending_admission_not_a_branch` |
| 130 | `traj::test_t130_no_ledger_events` |
| 131 | `traj::test_t131_append_only_and_visibility_history` |
| 132 | `traj::test_t132_decoration_does_not_create_version_and_gaps_visible` |
| 133 | `traj::test_t133_current_version_shown_above` |
| 134 | `traj::test_t134_anchor_page_noindex` |
| 135 | `traj::test_t135_no_cross_listing_routes` |
| 136 | `traj::test_t136_connection_other_display_name` |
| 137 | `traj::test_t137_causality_note` |
| 138 | `traj::test_t138_hidden_default_off` |
| 139 | `traj::test_t139_all_kinds_present` |
| 140・141 | `traj::test_t140_t141_no_magnitude_styling_or_time_scale` |
| 142 | `traj::test_t142_partially_redacted_marker` |
| 143 | `traj::test_t143_only_standing_necessity` |
| 144 | `traj::test_t144_view_overrides_no_version` |

## 離脱（指示書51・145〜156）

| 項目 | テスト |
|---|---|
| 145 | `leave::test_t145_community_leave_writes_member_left` |
| 146 | `leave::test_t146_project_leave_writes_event_with_joined_ref` |
| 147 | `leave::test_t147_left_participant_not_in_later_denominator` |
| 148 | `leave::test_t148_past_denominator_not_retroactive` |
| 149・150 | `leave::test_t149_t150_posts_remain_and_removed_from_list` |
| 151 | `leave::test_t151_after_leave_post_forbidden` |
| 152 | `leave::test_t152_double_leave_409` |
| 153 | `leave::test_t153_no_expulsion` |
| 154 | `leave::test_t154_rights_remain_after_leave` |
| 155 | `leave::test_t155_only_one_new_event_type` |
| 156 | `leave::test_t156_visibility_unchanged` |
| (a) | `leave::test_t051a_launcher_can_leave_but_not_last_one` |
| (c) | `leave::test_t051c_founder_bootstrap_cannot_leave`, `leave::test_t051c_founder_rights_end_but_fact_remains`, `leave::test_t051c_community_edit_requires_session_founder` |
| §8-1 | `leave::test_t051_reoffer_after_leave_allowed` |
| 画面 | `leave::test_t051_leave_affordance_rendered` |

## つながるの再設計（指示書55・55-2・161〜194）

| 項目 | テスト |
|---|---|
| 161 | `match_auth::test_t161_v4_match_self_only`, `match_auth::test_t161_legacy_match_self_only`, `match_auth::test_t161_necessity_id_of_others_is_forbidden`（指示書103 追補1 §1: 旧 POST /match を閉じた。legacy は 404/405 と url_map に無いことを確かめる） |
| 162 | `match_auth::test_t162_no_numbers_in_response`, `match_auth::test_t162_legacy_match_returns_ids_only`（指示書103 追補1 §1: 旧 POST /match を閉じた。legacy は鍵を置いても 404/405） |
| 163・164 | `connect_page::test_connect_has_no_sort_or_score`, `match_auth::test_t165_ui_no_longer_uses_limiting_axis_or_score` |
| 165 | `match_auth::test_t165_effective_axis_is_strongest_not_limiting` |
| 166 | `t55b_connect::test_t166_direction_b_is_computed`, `t55b_connect::test_t166_necessity_path_passes_owner_state` |
| 167 | `t55b_connect::test_t167_candidates_without_necessity_are_excluded`, `t55b_connect::test_t167_seeker_without_necessity_gets_no_necessity_state` |
| 168 | `t55b_connect::test_t168_directory_reads_v4_not_v3`, `t55b_connect::test_t168_connect_flow_does_not_use_v3_match` |
| 169・171 | `t55b_connect::test_t169_t171_directory_no_status_no_truncation` |
| 170 | `t55b_connect::test_t170_no_counts` |
| 172 | `t55b_connect::test_t172_templates_do_not_render_raw_ids`, `t55b_connect::test_t172_api_names_fall_back_to_label_not_id` |
| 183 | `t55b_connect::test_t183_prod_refuses_stub` |
| 184 | `t55b_connect::test_t184_stub_shows_no_results_but_other_screens_work`, `t55b_connect::test_t184_matching_available_follows_backend` |
| 186 | `t55b_connect::test_t186_engaged_are_excluded_from_results_not_directory` |
| 187 | `t55b_connect::test_t187_axes_are_summarized`, `t55b_connect::test_t187_public_axis_values` |
| 190 | `t55b_connect::test_t190_new_registrant_enters_pool_with_same_tag` |
| 191 | `t55b_connect::test_t191_stub_tag_is_separated_from_real_tags` |
| 192 | `t55b_connect::test_t192_startup_log_reports_backend_and_tag` |
| 193 | `match_auth::test_t193_no_unexpected_unauthenticated_write_routes` |
| 194 | `match_auth::test_t194_t161_profile_edit_self_only` |
| 178 | `t55d_handles::test_t178_label_is_name_with_handle`, `t55d_handles::test_t178_api_profile_carries_handle` |
| 179 | `t55d_handles::test_t179_unique_and_immutable`, `t55d_handles::test_t179_api_first_set_then_409`, `t55d_handles::test_t179_handle_cannot_be_another_subject_id`, `t55d_handles::test_t179_confirm_requires_handle_for_new_users`, `t55d_handles::test_t179_draft_preview_suggests_handle_from_seeker_id` |
| 188 | `t55d_handles::test_t188_profile_url_uses_handle`, `t55d_handles::test_t188_without_handle_stays_on_old_url` |
| 189 | `t55d_handles::test_t189_exception_change_once_and_old_retired`, `t55d_handles::test_t189_change_is_recorded_not_shown` |
| 173・182 | `t55c_connections::test_t173_t182_withdraw_removes_request_and_message`, `t55c_connections::test_t173_cannot_withdraw_others_request` |
| 174 | `t55c_connections::test_t174_double_offer_is_idempotent_and_shows_pending` |
| 177 | `t55c_connections::test_t177_dm_requires_connection` |
| 180 | `t55c_connections::test_t180_offer_message_optional_and_limited`, `t55c_connections::test_t180_offer_message_stays_at_top_of_conversation_and_can_be_retracted` |
| 181 | `t55c_connections::test_t181_only_recipient_reads_offer_message` |
| 185 | `t55e_audit_match::test_t185_no_matching_while_someone_lacks_current_tag`, `t55e_audit_match::test_t185_old_tag_rows_alone_do_not_stop_matching`, `t55e_audit_match::test_t185_postgres_query_counts_vectorized_only` |
| 55-4 §2 | `t55e_audit_match::test_audit_match_requires_token_and_pair`, `t55e_audit_match::test_audit_match_returns_both_directions_without_text`, `t55e_audit_match::test_audit_match_writes_nothing` |
| 55-3 §3 | `t55e_audit_match::test_necessity_vectors_carry_model_tag`, `t55e_audit_match::test_allow_stub_is_refused_on_render` |
| 55-5 §1・§2 | `t55f_approval_context::test_reason_for_incoming_offer`, `t55f_approval_context::test_reason_only_for_engaged_pairs`, `t55f_approval_context::test_reason_absent_when_matching_unavailable`, `t55f_approval_context::test_approval_screens_show_reason_and_offer_message` |
| 55-5 §3 | `t55f_approval_context::test_connect_card_has_offer_message_box` |
| 55-5 §4 | `t55f_approval_context::test_will_requirement_combines_s_and_u`, `t55f_approval_context::test_will_floor_is_unset_until_measured`, `t55f_approval_context::test_will_floor_excludes_when_set` |
| 55-5 §5 | `t55f_approval_context::test_mutual_requires_will_for_required_people` |

## 照合の段1（指示書56 v3・196〜204）

| 項目 | テスト |
|---|---|
| 196 | `t56_matching_stage1::test_t196_gamma_not_used`, `calibration_v4::test_h2_1_gamma_no_longer_affects_score` |
| 197 | `t56_matching_stage1::test_t197_c_not_used_resonance_is_a_only`, `calibration_v4::test_h2_3_c_channel_no_longer_moves_score` |
| 198 | `t56_matching_stage1::test_t198_directions_judged_separately` |
| 199 | `t56_matching_stage1::test_t199_mutual_only_when_both_directions_pass` |
| 200 | `t56_matching_stage1::test_t200_p_fixed_at_zero`, `calibration_v4::test_h2_3_p_is_fixed_at_zero` |
| 201 | `t56_matching_stage1::test_t201_will_floor_removed` |
| 202 | `t56_matching_stage1::test_t202_no_numbers_in_api_or_screen` |
| 203 | `t56_matching_stage1::test_t203_zero_result_reason_is_own_side_only` |
| 204 | `t56_matching_stage1::test_t204_c_deviation_recorded_in_docs` |

## 照合の段2〜3（指示書57・205〜220）

| 項目 | テスト（`t57_v5::`） |
|---|---|
| 205 | `test_t205_validation_rules[*]`, `test_t205_rule1_schema_version`, `test_t205_valid_v5_draft_saved_and_extra_numbers_dropped`, `test_t205_evidence_checked_against_raw_text`（指示書60 で語りの別欄を廃止） |
| 206 | `test_t206_purpose_ids_server_side_and_stable` |
| 207 | `test_t207_one_event_per_purpose_c3` |
| 208 | `test_t208_offer_change_changes_each_purpose_hash` |
| 209 | `test_t209_profile_structured_canon_version`, `test_t209_c1_c2_rows_still_recompute` |
| 210 | `test_t210_sentence_vectors_saved`, `test_t210_required_sentence_must_be_met` |
| 211・212 | `test_t211_t212_results_grouped_by_purpose_with_quote_pairs` |
| 213 | `test_t213_approval_reason_recomputed_from_refs` |
| 214 | `test_t214_offer_stores_purpose_and_refs_idempotent_per_purpose`, `test_t214_establish_uses_purpose_event_hash` |
| 215 | `test_t215_offer_message_box_only_for_offerer`（57 受理時の訂正 #5: 入力欄は申し出る側だけ） |
| 216 | `test_t216_v4_counterpart_matched_by_state` |
| 217 | `test_t217_trajectory_purposes_and_branch` |
| 218 | `test_t218_wording` |
| 219 | `test_t219_types_do_not_partition_comparison` |
| 220 | `test_t220_one_per_person_assumptions_removed` |
| 221 | `test_t57f_approval_does_not_carry_message` |
| 222 | `test_t57f_exclusion_is_per_purpose` |
| 223 | `test_t223_register_prompts_are_v5_revision2`（指示書60 で改訂2 に合わせて書き換え。改訂3 は 267） |

## 指示書58（テスト4の不整合の解消）— `tests/test_t58.py`

| 項目 | テスト |
|---|---|
| 224 | `test_t224_offer_side_is_never_a_necessity`, `test_t224_offer_half_is_its_own_block` |
| 225 | `test_t225_inbox_loads_reason_component_outside_title`, `test_t225_inbox_uses_session_identity_like_mypage` |
| 226 | `test_t226_zero_results_links_to_inbox_when_offers_pending` |
| 1-3（番号なし） | `test_t58_connect_header_wording` |
| 227 | `test_t227_quote_is_cut_at_sentence_boundary`, `test_t227_no_line_clamp_on_quotes_and_fold_exists` |

## 指示書60（構造化プロンプト v5 改訂2）— `tests/test_t60_prompt_v5r2.py`

| 項目 | テスト |
|---|---|
| 228 | `test_t228_two_prompts_dialogue_is_default` |
| 229 | `test_t229_prompt_text_matches_files_exactly` |
| 230 | `test_t230_no_separate_narrative_field` |
| 231 | `test_t231_handle_notice_near_step2` |
| 232 | `test_t232_zero_offers_accepted` |
| 233 | `test_t233_six_or_more_offers_rejected` |
| 234 | `test_t234_removed_offers_are_not_saved` |
| 235 | `test_t235_all_offers_removed_confirms_with_zero` |
| 236 | `test_t236_no_input_to_add_or_rewrite_offers` |
| 237 | `test_t237_removing_offers_does_not_bump_attempt` |
| 238 | `test_t238_evidence_matches_after_normalization` |
| 239 | `test_t239_missing_evidence_rejected_with_one_line` |
| 240 | `test_t240_evidence_saved_verbatim` |
| 241 | `test_t241_p_sharpness_and_gamma_dropped` |
| 242 | `test_t242_v4_json_still_registers` |
| 改訂2 §3 の 11・12（番号なし） | `test_t60_rules_11_12[*]`, `test_t60_forbidden_wording_does_not_apply_to_quoted_evidence` |

## 指示書61（共鳴の門・根拠の表示・生成元・改訂3）— `tests/test_t61_resonance_gate.py`

| 項目 | テスト |
|---|---|
| 243 | `test_t243_gate_blocks_low_resonance` |
| 244 | `test_t244_no_gate_when_gate_s_zero` |
| 245 | `test_t245_no_gate_when_uncertain` |
| 246 | `test_t246_direction_b_uses_their_purpose_numbers` |
| 247 | `test_t247_resonance_not_mixed_into_score` |
| 248 | `test_t248_gate_dropped_reason_not_shown_or_recorded` |
| 249 | `test_t249_v4_person_uses_will_as_destination` |
| 250 | `test_t250_audit_route_has_gate_values_public_does_not` |
| 251 | `test_t251_card_shows_need_to_offer_pair` |
| 252 | `test_t252_card_never_pairs_needs_with_needs` |
| 253 | `test_t253_approval_shows_direction_b_first` |
| 254 | `test_t254_v4_counterpart_shows_matching_state_slot` |
| 255 | `test_t255_no_similarity_values_on_screen` |
| 256 | `test_t256_revision3_json_accepted` |
| 257 | `test_t257_revision2_json_accepted_alpha_beta_dropped` |
| 258 | `test_t258_empty_generator_rejected_one_line` |
| 259 | `test_t259_slash_joined_evidence_accepted` |
| 260 | `test_t260_slash_part_missing_rejected` |
| 261 | `test_t261_slash_evidence_saved_verbatim` |
| 262 | `test_t262_generator_recorded_as_family_and_tag` |
| 263 | `test_t263_profile_structured_p3_covers_why_and_experience` |
| 264 | `test_t264_necessity_published_c4_without_alpha_beta` |
| 265 | `test_t265_p2_and_c3_events_verify_by_their_rules` |
| 266 | `test_t266_profile_shows_why` |
| 267 | `test_t267_register_prompts_are_revision3` |
| 番号なし | `test_t61_verify_c3_rows_written_with_integer_numbers`（c3 の整数値の検証） |

既存のテストの書き換え（指示書61）: 207（新しい版は c4）・209（v5 の宣言は p3）・218（見出しの文言）・224（見出し）・227（「全文を見る」）

## 指示書62（登録不能の再発防止）— `tests/test_t62_registration.py`

| 項目 | テスト |
|---|---|
| 268 | `test_t268_rev4_code_block_registers` |
| 269 | `test_t269_rev3_without_code_block_registers` |
| 270 | `test_t270_meta_source_values[*]` |
| 271 | `test_t271_slash_separated_quotes_all_present` |
| 272 | `test_t272_newline_separated_quotes_still_pass` |
| 273 | `test_t273_missing_quote_rejected_without_auto_add` |
| 274 | `test_t274_format_repaired_with_notice_and_counts` |
| 275 | `test_t275_no_notice_for_valid_json` |
| 276 | `test_t276_repair_does_not_affect_ledger` |
| 番号なし | `test_t62_copy_guidance_and_parse_error_next_step`、`tests/test_json_repair.py`（#135） |

既存のテストの書き換え（指示書62）: 238（比較の正規化を NFC と前後の空白だけに）・267（rev4）・205・239・260（根拠の文言）

## 指示書63 段階1（v5 表示の整理）

### PR-A（v5 の人の編集・再試行を止める）— `tests/test_t63a_v5_edit_guard.py`

| 項目 | テスト |
|---|---|
| 277 | `test_t277_v5_edit_and_retry_blocked` |
| 278 | `test_t278_v4_job_writes_nothing_for_v5` |
| 279 | `test_t279_purposeless_necessity_refused_for_v5` |
| 280 | `test_t280_v4_edit_and_retry_unchanged` |
| 281 | `test_t281_mypage_shows_rebuild_for_v5` |
| 番号なし | `test_t63a_v4_json_paste_refused_for_v5` |

### PR-B（監査ルートに文単位の対）— `tests/test_t63b_audit_sentences.py`

| 項目 | テスト |
|---|---|
| 282 | `test_t282_sentences_cover_all_needs_and_match_judgement` |
| 283 | `test_t283_top3_sorted_desc_at_most_three` |
| 284 | `test_t284_no_raw_text_evidence_or_generator` |
| 285 | `test_t285_token_required` |
| 286 | `test_t286_without_detail_unchanged` |
| 番号なし | `test_t63b_v4_counterpart_full_state_and_display_field` |

### PR-C（プロフィールの v5 表示）— `tests/test_t63c_profile_v5.py`

| 項目 | テスト |
|---|---|
| 287 | `test_t287_purposes_interest_means_for_both_offers_owner_only` |
| 288 | `test_t288_must_mark` |
| 289 | `test_t289_threshold_hides_needs_from_third_parties` |
| 290 | `test_t290_v4_profile_unchanged` |
| 291 | `test_t291_no_evidence_numbers_raw_for_third_parties` |
| 292 | `test_t292_trajectory_offers_not_for_third_parties` |
| 293 | `test_t293_order_and_owner_page` |

既存のテストの書き換え（指示書63 段階1 PR-C）: 216（マイページの 1 行の文言を「力になれること」の画面名に）

### PR-D（受信箱のカード化・承認を1か所に・見送る・経路の記録）— `tests/test_t63d_inbox_decline.py`

| 項目 | テスト |
|---|---|
| 294 | `test_t294_decline_only_in_normal_db` |
| 295 | `test_t295_exclusion_continues_after_decline` |
| 296 | `test_t296_reoffer_blocked_until_new_version`・`test_t296b_new_version_by_offerer_also_lifts` |
| 297 | `test_t297_only_receiver_can_decline` |
| 298 | `test_t298_offerer_sees_declined` |
| 299 | `test_t299_channel_recorded_not_shown` |
| 300 | `test_t300_card_reason_fields_one_way`・`test_t300b_mutual_direction_b_first_with_purpose`・`test_t300c_offer_time_basis_after_offerer_restructures` |
| 301 | `test_t301_v4_counterpart_whole_state_note` |
| 302 | `test_t302_no_reason` |
| 303 | `test_t303_single_approval_place` |

既存のテストの書き換え（指示書63 段階1 PR-D。承認の場面を受信箱だけにし、見出しを「応えるもの」に）:
253・213・215・`test_approval_screens_show_reason_and_offer_message`（55-5）

### PR-E（つながるのカード・一覧のラベル）— `tests/test_t63e_connect_cards.py`

| 項目 | テスト |
|---|---|
| 304 | `test_t304_match_card_rows_and_for_purpose` |
| 305 | `test_t305_no_offers_evidence_numbers_on_cards` |
| 306 | `test_t306_threshold_on_cards_and_directory` |
| 307 | `test_t307_directory_rows` |
| 308 | `test_t308_labels_order_and_note` |
| 309 | `test_t309_v4_card` |

既存のテストの書き換え（指示書63 段階1 PR-E。カードの段を足した）: 162（照合の結果のキー）・169/171（/seekers のキー）

## 指示書64

### PR-64A（力になれることの公開）— `tests/test_t64a_offer_public.py`

| 項目 | テスト |
|---|---|
| 310 | `test_t310_policy_three_places_only` |
| 311 | `test_t311_after_threshold_shown_to_third_parties`・`test_t311b_after_threshold_on_cards_and_reasons` |
| 312 | `test_t312_before_threshold_hidden`・`test_t312b_before_threshold_cards_and_reasons` |
| 313 | `test_t313_inbox_shows_offerer_offer_regardless` |
| 314 | `test_t314_third_party_no_evidence_numbers_raw` |

既存のテストの書き換え（指示書64 PR-64A。与え像を公開に変えた）: 287（閾値より前の版の条件に）・305（同）・162・169/171（キーに offers）・211（公開の版の注記）。
テストの共通設定（`tests/conftest.py`）に `POX_OFFER_PUBLIC_SINCE` の既定（過去の日時）を足した（壁時計に左右されないため）。

### PR-64B（指示書62-b の未実装分）— `tests/test_t64b_62b_followup.py`

62-b のテスト番号（277〜）は指示書63 段階1 で使われているので、続きの 315 から振った（指示書64 §2）。

| 項目 | 62-b | テスト |
|---|---|---|
| 315 | §1-1 範囲外の拒否 | `test_t315_gate_out_of_range_rejected` |
| 316 | §1-1 数値でない値の拒否 | `test_t316_gate_not_number_rejected`・`test_t316b_numbers_not_clamped_at_confirm` |
| 317 | §1-1 境界値 | `test_t317_boundaries_pass` |
| 318 | §1-2 `\\_` `\\*` `\\[` を補正しない | `test_t318_escaped_backslash_kept` |
| 319 | §2-1 文字列の中の全角の引用符 | `test_t319_curly_quotes_in_content_unchanged`・`test_t319b_curly_delimiters_fixed_content_kept` |
| 320 | §1-4 確認画面のハンドルの重なり | `test_t320_handle_taken_on_preview` |
| 321 | §3 プロンプト A の 139 行目 | `test_t321_prompt_a_line_139`（既存 229・267 は文書を読んで比べるので、そのまま通る） |
| 322 | §7 `\(` `\)` | `test_t322_math_parens_repaired`・`test_t322b_parens_inside_strings_untouched` |

既存のテストの書き換え: 179（`_handle_hint` に `handle_taken`）。

### §3（照合の見分ける力の調査スクリプト）— `tests/test_t64c_probe.py`

| 項目 | テスト |
|---|---|
| 323 | `test_t323_probe_runs_and_writes_results`（擬似ベクトルで最後まで動く・監査の g を再現する欄の割り当て・生テキスト等を書かない） |
| 324 | `test_t324_fictional_data_shape`（A 20・B 10・C 10、架空の人 18 人の内訳） |
| 325 | `test_t325_same_paths_no_production_local_ignored`（本番と同じ経路・本番に触れない・local/ をコミットしない） |

## 指示書65

### 65B-1（可用性の修正）— `tests/test_t65b1_availability.py`

| 項目 | テスト |
|---|---|
| 326 | `test_t326_others_keep_matching`（版の揃わない人がいても他の人の照合は動く・その人は候補に出ない） |
| 327 | `test_t327_self_stale_unavailable`（本人が揃っていなければ本人だけ準備中） |
| 328 | `test_t328_reason_not_stopped_by_others`（根拠も止まらない） |
| 329 | `test_t329_notice_is_system_state`（システムの状態として伝える） |

既存のテストの書き換え: 185（全員を止める → その人だけ外す）。

### 65-A（要素単位の接続の計測スクリプト）— `tests/test_t65a_element_probe.py`

| 項目 | テスト |
|---|---|
| 330 | `test_t330_probe_runs_rules_and_labels`（擬似の値で最後まで動く・規則の判定・ラベル一覧に数値を載せない・最終ラベルを引き継ぐ・生テキスト等を書かない）。**印 slow**: 通常の実行では飛ばし、`pytest --run-slow` か `POX_RUN_SLOW=1` で実行する（テストの中では約 7 分かかる。原因は未特定） |
| 331 | `test_t331_background_and_sets_versioned_with_provenance`（背景文集 bg-v1・群 el-v1 の件数・出どころ・ライセンス・本人の文を記録しない） |
| 332 | `test_t332_same_paths_pinned_no_production`（本番と同じ経路・モデルの revision の固定・transformers 4.x・本番に触れない・local/ をコミットしない） |

### 65B-2（2層の判定と目的ごとの表）— `tests/test_t65b2_two_layer.py`

| 項目 | テスト |
|---|---|
| 333 | `test_t333_c4_hash_changes_when_must_flips`（65-B §9-1: 必須の印を反転すると c4 の内容ハッシュが変わる） |
| 334 | `test_t334_elements_survive_failed_must`（届かない必須があっても要素の対が残る・上層は不成立） |
| 335 | `test_t335_no_must_purpose_has_no_upper`（欠かせない要素が無い目的には上層が無い・v4 の全文は欠かせない要素とみなす） |
| 336 | `test_t336_table_per_purpose_neutral_order`（結果の無い目的も表に出る・上層の印・目的全体の文言・id 順） |
| 337 | `test_t337_lower_layer_flag_closed_by_default`（下層の表示のフラグ `POX_LOWER_LAYER_OPEN` は既定で閉じる・要素の行を返さない） |
| 338 | `test_t338_lower_layer_rows_when_open`（開けると要素ごとに応える人が id 順で出る・数値なし） |
| 339 | `test_t339_engaged_pairs_get_element_reasons`（65-B §1-3: 関わっている組は上層が不成立でも要素の対が根拠に出る・関わっていない組と見送りには出ない） |
| 340 | `test_t340_upper_operating_point_is_a_setting`（追補 §3: 上層の作動点は設定値・未対応の形は止める） |
| 341 | `test_t341_interest_vectors_saved_at_registration`（関心のベクトルを登録時に保存・照合では使わない） |

既存のテストの書き換え: 211・213・244 の目的2 に欠かせない要素を置く（欠かせない要素が無い目的には上層が無いため）、57f（結果の無い目的も表に出る）。

### 65B-7（必須の優先度の変更・65-B 追補 §1）— `tests/test_t65b7_must_priority.py`

| 項目 | テスト（追補 §1-4 の番号） |
|---|---|
| 342 | `test_t342_only_necessity_published`（1: necessity.published が 1 件増え、profile.structured は増えない） |
| 343 | `test_t343_same_body_except_must_and_hash_changes`（2・3: 文・型・数値・evidence_commit・offer_hash が同じで必須だけが違い、ハッシュが変わる。内容ハッシュの検証が通る） |
| 344 | `test_t344_third_must_refused`（4: 目的ごとの上限を越える必須は版を書く仕組みが拒否。指示書70 §4-2 でマイページの切り替えは外した） |
| 345 | `test_t345_zero_musts_allowed`（5: 0 にできる・上層が無い・文言） |
| 346 | `test_t346_vectors_relinked_not_reembedded`（6: 埋め込みを呼ばず、新しい版の id に紐づけ直す） |
| 347 | `test_t347_next_match_uses_new_marks`（7: 次の照合から新しい印・目的の並びは登録の順・申し出中の組は申し出の時点） |
| 348 | `test_t348_only_owner`（8: 表示の GET は未ログイン 401。切り替えの POST は指示書70 §4-2 で外した（405）） |
| 349 | `test_t349_not_for_v4`（9: v4 の人には出ない） |
| 350 | `test_t350_no_change_no_version`（10: 何も変えずに保存したら版を書かない） |
| 351 | `test_t351_trajectory_shows_change`（追補 §1-3: 軌跡に日付と目的の名前だけ・第三者は必要像と同じ閾値・作り直しは当たらない） |

### 65B-3（門のラベル化）— `tests/test_t65b3_gate_label.py`

| 項目 | テスト |
|---|---|
| 248（書き換え） | `test_t248_gate_dropped_reason_not_shown_or_recorded`（閲覧者自身の目的の門はラベルとして出る・申し出の候補にしない・上層には出ない・値と「門」という語は出さない・記録しない） |
| 352 | `test_t352_inbox_own_gate_label`（受信箱: 自分の目的の門が閉じた要素一致はラベルつき・相手の目的の門の結果は出さない） |
| 353 | `test_t353_offer_candidate_by_own_gate`（門が立たない目的・門が通る目的では要素一致が申し出の候補・閉じた目的では候補にしない） |
| 354 | `test_t354_elements_compared_regardless_of_gate`（門が閉じても要素を比べる・門の結果は自分の目的の分だけ返す） |

既存のテストの書き換え: 302（根拠が無い相手を「どの要素にも応えない人」に。門で通らない相手は 65B-3 からラベルつきの要素一致が出る）、338（要素の行の人に offer_candidate）。

### 65B-4（申し出る前の根拠）— `tests/test_t65b4_preview_reason.py`

| 項目 | テスト（65-B §6-1 の制約） |
|---|---|
| 355 | `test_t355_self_times_other_only`（1・2: 自分 × 相手だけ・閲覧者の必要像 × 相手の文の対だけ・数値なし・他人として引けない） |
| 356 | `test_t356_population_independent`（3: 無関係な人を足しても同じ） |
| 357 | `test_t357_declined_excluded`（4: 見送りが効いている相手には出さない・承認待ちには出す） |
| 358 | `test_t358_no_profile`（5: 閲覧者に目的が無ければ返さない） |
| 359 | `test_t359_closed_upper_only_and_wording`（6: 閉じている間は上層の対だけ・通らなければ「要素単位の照合は準備中です」・開けると要素の対・無ければ「あなたの必要に応える文は見つかりませんでした」） |
| 360 | `test_t360_rate_limited`（7: 閲覧者ごとのレート制限） |
| 361 | `test_t361_other_sentences_follow_public_threshold`（8: 相手の文は公開の日時の閾値に従う） |
| 362 | `test_t362_profile_shows_preview_and_availability`（プロフィールに根拠の欄・照合できないときは「いま照合できません」） |

### 65B-5（提示の記録と、申し出への要素の記録）— `tests/test_t65b5_presentation_log.py`

| 項目 | テスト |
|---|---|
| 363 | `test_t363_closed_by_default_writes_nothing`（フラグ `POX_PRESENTATION_LOG_OPEN` は既定で閉じる・閉じている間は照合でも「開いた」でも何も書かない） |
| 364 | `test_t364_rows_written_when_open`（開けると、誰に・誰を・目的・要素・向き・判定の版・時刻・見せた／開いたが書かれる・台帳には書かない・数値は持たない） |
| 365 | `test_t365_retention`（保存期間 `POX_PRESENTATION_RETENTION_DAYS`（既定 180 日）を過ぎた行は消える） |
| 366 | `test_t366_offer_records_element`（申し出に、どの要素についての申し出かを記録する・範囲外や目的なしは 400） |

### 65B-6（与え像だけの人を候補に・根拠が無い理由の区別）— `tests/test_t65b6_supply_and_wording.py`

| 項目 | テスト |
|---|---|
| 367 | `test_t367_offer_only_person_is_supply_candidate`（与え像だけの人が供給側の候補に出る・求める側には出ない・応えなければ出ない） |
| 368 | `test_t368_availability_wording`（可用性は「いま照合できません」。受信箱の根拠も「根拠はありません」と分ける） |
| 369 | `test_t369_wording_split`（65-B §5 の文言の書き分け: 要素・目的全体・可用性・下層が閉じている間） |

既存のテストの書き換え: 55f・328（照合できないときの根拠の応答に `status: "unavailable"`）。

### 66 順4（背景文集 bg-v2・正解集合 el-v2）— `tests/test_t66a_background_v2.py`

| 項目 | テスト（registration_v2 §2・§3） |
|---|---|
| 370 | `test_t370_background_v2_sections_split_and_provenance`（40 分野・束ごとの文末の型の数・型ごとに i mod 4 = 0 を推定用・必要像の形はすべて推定用・条件の全文が registration_v2 と同じ・bg-v1 を残す） |
| 371 | `test_t371_element_sets_v2_c_hn_and_spot_check`（C 群 36 文＝el-v1 の 12 ＋ 足した 24・hard negative a 30／b 30・抜き取りの番号が seed 6604 で再現する・本人の文を伏せたほかは条件の全文） |
| 372 | `test_t372_no_personal_text_committed`（本人の必要像の文が文集に入っていない） |

### 66 順6（PR-66B: bg-v2 での計測）— `tests/test_t66b_element_probe_v2.py`

| 項目 | テスト（registration_v2 §4〜§7） |
|---|---|
| 373 | `test_t373_rule_arithmetic_and_grids`（上限 0.2405%・π＝1%／10% の値・約 2400 と 1200 での片側 95% 上限・作動点の格子（g の差 41 点・R 61 点・クロスエンコーダ 101 点）・案の並び） |
| 374 | `test_t374_persons_and_scheme_definitions`（負例の人物 599 人・5 文ずつ重ねない・正例の背景 4 文（seed 6601・6602）・b-1・硬い／軟らかい b-2・b-3 の定義・関心型の要素の比べる組） |
| 375 | `test_t375_runs_outputs_and_rules`（擬似の値で最後まで動く・報告する作動点の選び方・試行の数・「判断できない」の hard negative を数えない・母集団非依存性・生テキスト・根拠・門の申告値・本人の文を書かない）、`test_t375b_pinned_and_no_production`（文集と版の固定・本番に触れない・手元のファイルをコミットしない） |

### 66C 追補（参考値の追加）— `tests/test_t66c_injection.py`

| 項目 | テスト（指示書66C 追補 §1-3） |
|---|---|
| 379 | `test_t379_injection_set_fixed_before_measurement`（注入文 5 種類 × 5 組・基の文の文字を残して言葉を足すだけ・新しい会話が条件だけから書いた） |

### 66 上層の連言の別の形（参考値）— `tests/test_t66_upper_distinct.py`

| 項目 | テスト |
|---|---|
| 380 | `test_t380_distinct_cover_assignment`（必須ごとに互いに違う文を割り当てる（1 文は 1 つの必須だけ）・割り当てのやり直し・必須の無い目的・本番に触れない） |
### 66 順7（PR-66C: L の計測）— `archive/66c/tests/test_t66c_element_probe_l.py`（**アーカイブ。2026-11-10 から CI で走らせない**）

| 項目 | テスト（registration_v2 §5-2・§6・§8） |
|---|---|
| 376 | `test_t376_prompt_tokens_and_grids`（プロンプトとハッシュ（登録の値は {n}・{o} の形）・YES／NO の token id・δ_L の格子 81 点・C2+b-1+L の 41 × 81・同点は δ → δ_L の大きいほう） |
| 377 | `test_t377_pairs_role_only_and_det_subset`（L は役割の 4 要素だけ・関心型には当てない・決定性の部分集合（48 対の該当分・hard negative × 役割の要素・背景 200 対。seed 6603）） |
| 378 | `test_t378_score_analyze_outputs`（擬似のスコアで最後まで動く・保存済みの対は計算しない・決定性 5 回・参考のモデル・本人と PA の文・生テキスト・根拠を書かない）、`test_t378b_pinned_and_no_production`（モデルと dtype の固定・生成させない・本番に触れない） |

### 66 順8（PR-66D）書き直しの指示の固定 — `tests/test_t66d_rewrite_fixed.py`

| 項目 | テスト（指示書66D §3-1） |
|---|---|
| 386 | `test_t386_rewrite_prompts_fixed_before_measurement`（書き直し・C 群・hard negative a の指示の sha256・必須は 1〜2・目的の種類（補完／共鳴）・C 群は要素あたり 6 文・忠実性の組み方と seed 6605・hard negative の確認の seed 6607・L を走らせない・個人の文を入れない） |

### 66 順8（PR-66D）忠実性の組と計測 — `tests/test_t66d_rewrite_probe.py`

| 項目 | テスト（指示書66D §1-2・§2・§3） |
|---|---|
| 397 | `test_t397_faithfulness_pairs_rule`（同じ目的の中だけで組む・R→O をすべて先に入れ O→R で足す・同点は並びの前・枠より多ければ seed で選ぶ・消えた必要の候補・対応する元の要素） |
| 398 | `test_t398_rewrite_substitutes_elements_only`（必要像・C 群・hard negative a だけを差し替え、向かう先・門・背景・b はそのまま・元を書き換えない・AUC・C6m と L を測らない） |

### 67 上層の印の保留 — `tests/test_t67_upper_badge.py`

| 項目 | テスト（指示書67 §1-4） |
|---|---|
| 381 | `test_t381_related_hides_upper_for_unrelated`（既定 related: 関わっていない組には、つながるの表・「あなたを必要としている相手」・申し出る前の根拠のどれにも上層の成否を出さない。上層が通る相手と通らない相手で同じ応答。成立しない文言も出さない） |
| 382 | `test_t382_related_keeps_engaged_pairs`（申し出中・承認待ち・接続中の組では、いまと同じ表示（all と同じ中身）） |
| 383 | `test_t383_all_restores_current_behavior`（all に戻すといまの振る舞い。知らない値は related） |
| 384 | `test_t384_upper_still_computed_and_audit_sees_it`（related でも上層の計算をする。監査のルート（トークン必須）では成立が見える） |
| 385 | `test_t385_lower_layer_flag_stays_closed`（下層の表示のフラグは閉じたまま） |

### 68 接続の説明・段階1（契約・確かめ・レンダラ）— `tests/test_t68_explanation.py`

| 項目 | テスト（指示書68 §7。合成データは架空の人だけ） |
|---|---|
| 387 | `test_t387_schema_accepts_fixtures_and_rejects_bad`（§7-1: スキーマに通る・形の違うもの（版なし・ラベルの外・40 字超・状態の外・数値の欄・種類の外）を弾く・output_digest） |
| 388 | `test_t388_reader_wording`（§7-2: 画面1・2 は「あなた」「〇〇さん」、画面3 は両方ともユーザー名。記号が残らない。本文に名前・「あなた」を持たない） |
| 389 | `test_t389_purpose_order_is_profile_order`（§7-3: 目的はプロフィールの順。成否・JSON の並びで変わらない） |
| 390 | `test_t390_failed_checks_are_not_shown`（§7-4: 引用の実在・句の長さ・R1/R2 の述語・補充しない・禁止の語・呼び方・閉じた語彙・数値。落ちた部分を出さない。補完で R4 だけは explained にしない） |
| 391 | `test_t391_screen3_is_saved_screen2_with_names_only`（§7-5: 画面2 で保存した表示を、画面3 は呼び方の置き換えだけで描く。再生成しない） |
| 392 | `test_t392_states_render_without_breaking`（§7-12: 状態（stale・補足あり・deleted・pending・疎・v4 の相手）で崩れない。pending と explained の無いカードは出さない） |
| 393 | `test_t393_no_upper_badge_no_numbers_and_footer`（§7-13: 上層の印を出さない・数値を出さない・AI の説明の注記と「補足する」・LLM を使わない） |
| 394 | `test_t394_resonance_labelled_not_complement`（補完と共鳴の区別。R4 は「補完ではない」） |
| 395 | `test_t395_same_target_two_viewers_differ`（§5-1 の 5: 同じ相手を 2 人の見る人から見て説明が違う） |
| 396 | `test_t396_quotes_open_original_in_one_step`（根拠の印から原文を 1 回の操作で開ける。句は原文の連続した部分） |

### 68 §9-3（接続の説明の画面1〜3・保存・フラグ・取り込み）— `tests/test_t68_screens.py`

| 項目 | テスト（指示書68 §7 の 5〜12・§1-2・§4-6。合成データは架空の人だけ） |
|---|---|
| 399 | `test_t399_screen2_saves_and_screen3_needs_confirmation`（§7-5・6: 読んだ版と違えば申請しない（409）・画面2 の表示をそのまま保存（鍵付きのハッシュ）・画面3 は名前だけで再生成しない・確認のチェックが無いと承認できない） |
| 400 | `test_t400_decline_without_confirmation`（§7-6: 見送りは確認なしでできる） |
| 401 | `test_t401_approve_supplement_shown_after_connected`（§7-7: 補足つきの承認（400 字まで）が保存され、接続の画面に出る。読む人ごとの呼び方・承認の後は「補足する」を置かない） |
| 402 | `test_t402_decline_supplement_delivered_once_and_render_deleted`（§7-7・8: 補足つきの見送りは申請した人に一度だけ届き、本文と補足が残らない） |
| 403 | `test_t403_withdraw_deletes_render_and_self_supplement_stays_private`（§7-8: 取り下げで表示が消える・画面1 の補足は運営だけ（相手に届かない）） |
| 404 | `test_t404_digest_key_required_and_rotation`（§7-9: allowlist・on で鍵が無い・短いと起動しない・鍵の識別子・ひとつ前の鍵で古い記録を確かめる・鍵をログに出さない） |
| 405 | `test_t405_off_is_unchanged`（§7-10: off（既定）・知らない値では今と同じ。版もチェックも要らない・何も保存しない） |
| 406 | `test_t406_allowlist_only`（§7-11: 許可リストの組だけ・どちら向きでも・@ハンドルでも書ける・形の違う組とファイルは閉じる・on でもデータの無い組は出さない） |
| 407 | `test_t407_list_zero_one_many`（§7-12・§2-2: 一覧は 0 件・1 件・多件・10 件ずつ・並びはデータの順・pending は出さない・逆の向きだけの説明・数値と件数を出さない） |
| 408 | `test_t408_states_directions_and_v4_heading`（§7-12・§1-2・§4-6: 向きのレコードに分けて組み立て直しても同じ・向きの形のファイル・v4 の相手の見出し・stale・補足・deleted・画面の部品） |
| 409 | `test_t409_ops_import_route`（§5-2 案 B: トークンが未設定・短い・無い・違えば 404・定数時間・件数と通過の可否だけを返す（文・ラベル・subject を出さない）・何度送っても同じ・BOM 付きを読む・ハンドルを直せない人の向きと確かめに落ちた向きは保存しない・① に人の名前があれば落とす・トークンを消すと 404） |

### 69 段階2 順1（説明の生成の仕組み・候補・保存と作り直し・計測）— `tests/test_t69_generation.py`

| 項目 | テスト（指示書69 §7 の 1〜12・§5。モデルは fixed だけ。合成データは架空の人だけ） |
|---|---|
| 410 | `test_t410_fixed_pipeline_end_to_end`（§7-1: 段1 → 確かめ → 段2 → 確かめ が fixed で最後まで通り、段階1 の描き方で出る・合成データのカードを再現する・プロンプトのファイルの sha を固定） |
| 411 | `test_t411_stage2_sees_only_checked_pairs`（§7-2: 段2 の入力は、確かめ済みの句・ラベル・見出し・種類・目的の参照だけ。原文は渡さない） |
| 412 | `test_t412_injection_is_dropped`（§7-3: 入力の文の中の指示に従った句・① は落ちる・モデルに渡す文から URL を除く・決まりの形でない ① と、句に無い語の ① は落ちる） |
| 413 | `test_t413_same_key_once_and_regenerate_on_change`（§7-4: 同じ鍵は二度作らない・読む欄が変わったら未承認は作り直し、承認済みは作り直さず「承認時の説明」と古い印） |
| 414 | `test_t414_version_bump_marks_superseded`（§7-5: 版を上げても全体を作り直さない。印をつけ、開いた向きだけ作り直す） |
| 415 | `test_t415_daily_limit_and_neutral_order`（§7-6: 1 日の上限を超えたら作らない・出さない・subject の順で作る（点の高い順ではない）・「準備中」と出さない） |
| 416 | `test_t416_candidates_do_not_use_upper`（§7-7: 上層の関数を呼ぶと失敗する状態でも候補を出せる・候補の線（C2+b-1・δ −0.020）と judgment_version の記録） |
| 417 | `test_t417_bound_only_with_permission`（§7-8: 「縛られているもの」は許可が無ければ使わない・O の側では使わない・許可を外すと鍵が変わり作り直す） |
| 418 | `test_t418_r4_only_complement_vs_resonance`（§7-9: 補完の目的で R4 だけなら出さない・共鳴なら出す・目的の種類の仮の規則（§4-4 の案）） |
| 419 | `test_t419_no_generation_without_consent`（§7-10: 新しい同意をしていない人の説明は作らない。説明の同意だけの版 2026-11-expl-v1）（指示書70 §4-3 で、版はポリシーの 2026-11 に一本化。指示書103 で 2026-12） |
| 420 | `test_t420_backend_off_imports_only`（§7-11: off（既定）では取り込み分だけ・知らない値は off・本番で fixed・local は起動しない・server は段階3 まで使えない） |
| 421 | `test_t421_no_external_api_calls`（§7-12: 説明の部品と計測のスクリプトに、外部の API を呼ぶコードが無い） |
| 422 | `test_t422_measure_runs_end_to_end`（§5: 計測の仕組みが fixed で最後まで通る・決定性・段2 に原文が漏れない・文を書かない） |

### 69 段階2 順3（合意の記録・削除・許可・目的の種類・同意・公開の切り替え）— `tests/test_t69_agreement.py`

| 項目 | テスト（指示書69 §4・§7-13。KAORU の確認 2026-11-10） |
|---|---|
| 423 | `test_t423_agreed_only_when_both_confirmed`（§7-13: 両方の確認がそろって接続が成立したときだけ explanation.agreed を書く・申請だけ・見送りでは書かない・① と句と補足の本文は入れない・接続のイベントは変えず、合意の側から connection_ref で指す（案 B）・generation_digest） |
| 424 | `test_t424_pair_digest_is_keyed`（§4-2 (1)(2): pair_digest は a1 の HMAC・句も HMAC（素のハッシュではない）・鍵が違えば違う・generation_digest はモデル・revision・プロンプトの sha のハッシュ） |
| 425 | `test_t425_delete_keeps_hash_and_records_redaction`（§4-2 (5): 既定は数えるだけ・本文・表示・補足・向きのレコードが消え、ハッシュと台帳のイベントは残る・redaction.recorded（hash_kind explanation）・画面は「本文は削除されました」・台帳の鎖が壊れない） |
| 426 | `test_t426_anchor_includes_agreed`（§4-2 (7): 日次のアンカーの root に、合意のイベントも含まれる） |
| 427 | `test_t427_bound_permission`（§4-3: 「縛られているもの」の許可は既定で使わない・切り替えるたびに版を上げる・変えたら作り直しのきっかけ・マイページの文言）（指示書70 §4-2 でマイページの切り替えと設定の道を外した: 既定で使わない・道は 404） |
| 428 | `test_t428_purpose_kinds`（§4-4: 仮の規則・本人が選び直すと「仮」が外れる・形の違う値と他人の目的は 400・生成の入力に使う・「仮」はマイページだけ）（指示書70 §4-2 で選ぶ道と表示を外した: 仮の規則で生成の入力に使う・どの画面にも出さない） |
| 429 | `test_t429_explanation_consent`（§4-5: 説明の同意だけ別の版・terms.accepted に文書の種類と版と文のハッシュ・一度だけ・取り込み分は同意の前でも出る・同意の文言・ポリシーの節・登録とマイページ）（指示書70 §4-3 でポリシーの版に一本化: 説明だけの同意は数えず記録は残す・POST /api/my/policy_consent・本文のハッシュ。指示書103 で版 2026-12・6-2 の適用の文は 2026年12月の版） |
| 430 | `test_t430_private_switch_recorded`（§4-6: 「非公開にする」の値を申請者・承認者ごとに記録する・台帳には入れない・画面2・3 の切り替え） |


### 69 順3 の確認（2026-11-10）— `tests/test_t69_binding.py`

| 項目 | テスト |
|---|---|
| 431 | `test_t431_imported_binds_to_live_necessity`（取り込み分を、引用元の必要像の文で本人の目的の id と c4 に結びつける・取り込みの応答に結びつきの数・a1 の必要の側が null にならない・残した a1 で pair_digest を確かめ直せる・手作り（fixed）は残る・実在しない subject は保存しない）、`test_t431b_v4_person_binds_by_necessity_text`（v4 の人は必要像の本文で結びつける） |
| 432 | `test_t432_local_requires_explicit_model`（local は既定のモデルを持たず、モデルと revision を明示しないと起動しない） |
| 433 | `test_t433_66c_archived`（66C の道具を archive/66c/ に移し、CI のテストから外す） |


### 70 §4 画面の整理 — `tests/test_t70_screens.py`

| 項目 | テスト（指示書70 §6 の 4〜7） |
|---|---|
| 434 | `test_t434_mypage_has_no_switches`（§6-4: マイページに必須・種類・縛られているものの切り替えと説明の同意の欄が無い・必須は表示だけ・構造化し直す入口は残る・外した道は 404／405） |
| 435 | `test_t435_policy_update_once`（§6-5: 既存の利用者にポリシー更新の同意が一度だけ出る（ログインとマイページ・セッションに 1 回）・同意すると terms.accepted に版と本文のハッシュ・もう出ない・同意するまで説明は作らない）、`test_t435b_register_single_consent`（登録の同意は 1 つのチェック・版は app.TERMS_VERSION）（指示書103 §2-2: 初めての人はリンクを開いても記録せず、確認の画面（§1-5）を出す・見出しは「プライバシーポリシーが更新されました。」・登録の確定では照合の計算より先に記録する） |
| 436 | `test_t436_connect_page`（§6-6: つながるに「照合の結果」の節が無い・「つながる意味が見つかった相手」の見出しと新しい冒頭の説明・受信箱の案内は残る） |
| 437 | `test_t437_directory_rows`（§6-7: 登録者一覧は表示名（@ハンドル）と目的の見出しだけ・v4 の人は一行紹介だけ・絞り込みと並びは今のまま） |


### 70 順2・§5（rev5 A・c5・p4・構造化の値・69 の表の運用）— `tests/test_t70_rev5.py`

| 項目 | テスト（指示書70 §6 の 1・2・8・9 と確認 2026-11-11） |
|---|---|
| 438 | `test_t438_rev5a_accepted_and_validated`（§6-1: rev5 A の 種類・説明への使用を受け付けて保存・値の外は 1 行で弾く・必須 0 は可・3 つは不可） |
| 439 | `test_t439_older_json_accepted_with_nulls`（§6-2: v5r4-B・v5r4-A・v5r3-A・source なしは今までどおり・種類と説明への使用は null・c5／p4 で書く・説明は仮の規則で、縛られているものは使わない） |
| 440 | `test_t440_prompt_files_and_register_page`（§6-8: プロンプトの sha256（A rev5・B rev4）と、登録画面がそのファイルから読むこと） |
| 441 | `test_t441_generation_uses_structured_choices`（§6-9: 説明の生成が構造化の 種類 と 説明への使用 を使う・69 の別の表は読まない） |
| 442 | `test_t442_c5_p4_hashes`（§3: c5・p4 は選んだ値と null を区別・c4・p3 の記録はその規則のまま確かめる・文が同じならベクトルを紐づけ直す・種類 null の同じ内容は版を足さない） |
| 443 | `test_t443_ops_counts_and_clear`（確認 2・4: v5r4-B の登録と 69 の表の行数を件数だけ数える・環境変数のときだけ行を消す・台帳は変わらない） |


### 71 接続の説明の表示 v0.5 — `tests/test_t71_explanation_v05.py`

| 項目 | テスト（指示書71 §9） |
|---|---|
| 444 | `test_t444_summary_follows_states`（§9-1: 要旨が目的ごとの状態どおり・出さない目的と逆の向きは入れない） |
| 445 | `test_t445_state_lines`（§9-2: 状態の 1 行が表どおり（すべて／一部／確かめる）・数値と割合が出ない） |
| 446 | `test_t446_basis_folded_and_open_on_screen3`（§9-3: 根拠と確かめられることは <details> の中・画面1・2 は閉じ、画面3 は開く） |
| 447 | `test_t447_reverse_frame_not_folded`（§9-4: ⑥ の枠・見出し・①・状態の 1 行は畳まない） |
| 448 | `test_t448_check_section_replaces_unknown`（§9-5: 古い文が出ない・missing_must は確かめられることの節に、欠かせない要素が先・同じ要素は 1 回） |
| 449 | `test_t449_supplement_note`（§9-6: 補足の案内の 1 文（画面1・3）） |
| 450 | `test_t450_footer`（§9-7: 注記の新しい文） |
| 451 | `test_t451_saved_display_is_not_redrawn`（§9-8: v0.4 で保存した表示は描き直されずにそのまま出る） |
| 452 | `test_t452_names_in_summary_and_states`（§9-9: 画面3 に「あなた」が残らない・要旨と状態の 1 行にも呼び方の置き換えが効く） |


### 103（と追補1）ポリシーの版 2026-12・押したときだけ同意・同意するまで PC に送らない・外の AI を呼ばない — `tests/test_t103.py`

既存のテストの書き換え（指示書103 §2-4。同意のテストは弱めていない）: 161・162（旧 /match を閉じた）・419・429（版 2026-12）・435（初めての人の確認）・479・481（2026-11b の文は `tests/t103_policy.py` の `revert_103` で戻して確かめる・更新のお知らせは §1-4 の文）・310（`_revert_69` の前に 103 の直しを戻す）・`test_auth_ledger`（初回は subject.created だけ）・説明の仕組みのテスト 574・589・597・600（ポリシーと合う版でなければ積まない・入れないことを先に確かめ、その後は門を外して仕組みを見る）・ベクトルのテスト（同意した人として）。

| 項目 | テスト（指示書103 §2-4・追補1 §1〜§3） |
|---|---|
| 751 | `test_t751_link_open_does_not_consent`（リンクを開いても subject.created だけ・確認の画面を開いても記録しない・「同意する」で 1 回だけ・もう出ない） |
| 752 | `test_t752_old_version_sees_update`（前の版だけの人には更新のお知らせ・前の版だけでは送らない・押すと 2026-12 を 1 回） |
| 753 | `test_t753_register_without_consent_sends_nothing`（同意しないで登録すると、その人の文を PC に 0 回・登録は成立・同意すると待っていた計算をする・二度目は何もしない） |
| 754 | `test_t754_register_with_consent`（登録の画面で同意して確定すると、照合の計算より先に記録し、その場で計算） |
| 755 | `test_t755_edit_saved_but_computation_waits`（編集は保存・前の数値のまま・送らない・同意すると計算し直す） |
| 756 | `test_t756_retry_and_backfill_same_gate`（再試行・欄の後追い・文単位も同じ門・必要像の無い再試行は登録のやり直しへ） |
| 757 | `test_t757_explanation_needs_current_consent`（v18：前の版だけの人がいる組は 0 回・同意すると作る） |
| 758 | `test_t758_matching_offer_approval_without_consent`（同意していなくても照合・申し出・承認が動く・送らない） |
| 759 | `test_t759_no_external_ai_even_with_key`（鍵を置いても、登録・編集・照合・再試行・移行の人・説明で外へ 0 回） |
| 760 | `test_t760_no_external_ai_url_in_loaded_code`（app が読み込むコードに外の AI の URL・鍵の名前が無い・render.yaml・/match が無い） |
| 761 | `test_t761_explain_policy_gate`（v07・v17・hf_jobs（許可 1 でも）は積まず・送らず・運営の口に理由の種類）、`test_t761b_v18_local_http_generates`（v18・local_http は作る・見回りもこの版だけ） |
| 762 | `test_t762_noindex_on_profile_pages`（/u/・/profile/・/api/profile/・/api/timeline/ に noindex） |
| 763 | `test_t763_section1_sentences_on_each_screen`（§1 の文が画面ごとに一字も変えずに入っている。追補1 §3 で替えた所は追補1 の文） |
| 764 | `test_t764_privacy_edits_only`（103 の直しの組を戻すと main と同じ） |
| 765 | `test_t765_one_gate`（門は _pc_send_allowed の 1 つ・PC に送る 3 つのジョブが通る・説明の入力も同意で止まる） |
