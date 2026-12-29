# ruff: noqa: E501 - one line per moved test
"""Where every test of the one-package bridge went.

A test that kept its name is found by it. The rest are listed here with what enforces their rule
now: a test of another package, or scenarios of the parity corpus, which run the reference and
this code side by side. Integration: it reads the old tests from the repository's history.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
APPS = HERE.parents[1]
sys.path.insert(0, str(HERE / "parity"))

ALERTS, ITEMS, ROUTES = (
    "agent-sessions/test_alerts",
    "agent-sessions/test_items",
    "agent-sessions/test_routes",
)
SETTINGS, DELIVERY, SESSIONS = (
    "agent-sessions/test_settings",
    "agent-sessions/test_delivery",
    "agent-sessions/test_sessions",
)  # noqa: E501
SERVICE, TALK = "agent-sessions/test_service", "agent-sessions/test_conversation"
RUNTIME, SPEC = "claude-sessions/test_runtime", "claude-sessions/test_workerspec"
HEARD, SAYS = "slack-bridge/test_listener", "slack-bridge/test_cli"

MOVED: dict[str, str] = {
    # test_alerts.py
    "test_trigger_matches_regardless_of_accents_case_emoji_and_spacing": f"{ALERTS}::test_the_trigger_ignores_accents_case_emoji_and_spacing",
    "test_every_labelled_line_is_parsed_and_the_key_found": f"{ALERTS}::test_every_labelled_line_is_parsed_without_its_markup",
    "test_bold_labels_are_parsed_without_the_markup": f"{ALERTS}::test_every_labelled_line_is_parsed_without_its_markup",
    "test_a_reply_in_a_tracked_thread_is_routed": f"{ALERTS}::test_a_reply_in_a_tracked_thread_is_an_event",
    "test_a_reply_from_an_ignored_user_is_not_routed": f"{ALERTS}::test_replies_that_are_not_events",
    "test_a_reply_in_an_untracked_thread_is_not_routed": f"{ALERTS}::test_replies_that_are_not_events",
    "test_a_reply_quoting_the_trigger_does_not_become_a_new_alert": f"{ALERTS}::test_replies_that_are_not_events",
    "test_feature_off_means_the_channel_is_just_another_ignored_channel": f"{HEARD}::test_the_other_channels_are_ignored",
    "test_control_channel_is_unaffected": f"{HEARD}::test_the_control_channel_keeps_dropping_bot_id_posts",
    "test_unset_channel_turns_the_feature_off": "parity:cli_routes_check_none",
    "test_a_channel_without_a_trigger_is_refused": f"{ROUTES}::test_half_a_set_of_old_variables_is_refused",
    "test_a_full_configuration_loads": f"{ROUTES}::test_the_old_variables_are_one_equivalent_route",
    "test_alert_prompt_carries_the_fields_the_link_and_the_instructions": f"{ALERTS}::test_an_alert_prompt_is_exactly_what_a_worker_has_always_read",
    "test_dispatch_persists_the_message_permalink_for_failure_notices": f"{HEARD}::test_a_worker_that_cannot_be_used_is_announced_in_the_control_channel",
    "test_reply_prompt_marks_the_text_as_data": f"{ALERTS}::test_a_reply_prompt_names_the_item_and_its_handler",
    "test_a_stopped_worker_in_the_route_mode_is_woken_without_flags": f"{RUNTIME}::test_a_stopped_worker_in_its_mode_is_woken_without_flags",
    "test_a_worker_in_another_or_unknown_mode_is_relaunched_in_the_route_mode": f"{RUNTIME}::test_a_background_worker_in_another_or_unknown_mode_is_relaunched",
    "test_a_saved_launch_option_that_differs_relaunches_the_worker": f"{RUNTIME}::test_a_saved_launch_option_that_differs_relaunches_it",
    "test_a_remembered_worker_is_resumed_with_the_route_flags_when_no_longer_listed": f"{RUNTIME}::test_a_remembered_worker_is_resumed_with_flags_when_no_longer_listed",
    "test_a_comma_separated_channel_list_loads": f"{ROUTES}::test_the_old_variables_are_one_equivalent_route",
    "test_an_alert_in_the_control_channel_takes_only_the_alert_path": f"{TALK}::test_an_alert_never_reaches_the_control_path_even_without_dedup",
    "test_the_phrase_channel_still_needs_its_phrase_next_to_a_star_channel": f"{ALERTS}::test_top_level_messages_that_are_not_events",
    "test_the_operator_own_question_in_a_star_channel_is_not_routed": f"{ALERTS}::test_top_level_messages_that_are_not_events",
    "test_an_empty_message_in_a_star_channel_is_not_routed": f"{ALERTS}::test_top_level_messages_that_are_not_events",
    "test_the_bridge_own_post_in_a_star_channel_is_never_routed": f"{HEARD}::test_the_bridge_own_bot_user_is_never_an_alert",
    "test_thread_replies_in_a_star_channel_follow_only_tracked_questions": f"{ALERTS}::test_replies_that_are_not_events",
    "test_question_prompt_names_the_channel_and_marks_the_text_as_data": f"{ALERTS}::test_a_question_prompt_marks_the_text_as_data",
    "test_phrase_alert_prompt_names_its_channel": f"{ALERTS}::test_an_alert_prompt_is_exactly_what_a_worker_has_always_read",
    "test_channel_triggers_load": f"{ROUTES}::test_the_old_variables_are_one_equivalent_route",
    "test_a_malformed_channel_trigger_is_refused": f"{ROUTES}::test_half_a_set_of_old_variables_is_refused",
    "test_a_trigger_for_an_unwatched_channel_is_refused": f"{ROUTES}::test_a_bad_value_is_refused",
    "test_a_redirect_out_of_slack_is_refused": "slack-bridge/test_files::test_an_external_file_is_never_fetched",
    "test_the_global_trigger_is_optional_only_when_every_channel_has_its_own": f"{ROUTES}::test_the_old_trigger_is_optional_when_every_channel_has_its_own",
    "test_backfill_routes_untracked_alerts_and_questions_oldest_first": f"{ALERTS}::test_the_catch_up_sends_what_nobody_sent_oldest_first",
    "test_backfill_resends_a_tracked_message_nobody_took_while_its_thread_is_empty": f"{ALERTS}::test_the_catch_up_resends_what_only_the_gateway_touched",
    "test_backfill_skips_anything_with_a_reply_in_either_kind_of_channel": f"{ALERTS}::test_the_catch_up_leaves_answered_and_foreign_messages",
    "test_backfill_ignores_thread_replies_bot_posts_and_the_operator": f"{HEARD}::test_catch_up_reads_slack_as_the_listener_does",
    "test_backfill_reads_only_the_configured_window_and_can_be_turned_off": f"{ALERTS}::test_the_window_is_the_routes_and_zero_turns_it_off",
    "test_backfill_survives_an_unreadable_channel": f"{ALERTS}::test_one_unreadable_channel_does_not_hide_the_rest",
    "test_backfill_hours_is_validated": f"{ROUTES}::test_half_a_set_of_old_variables_is_refused",
    "test_a_forwarded_email_without_the_phrase_is_ignored": f"{HEARD}::test_a_forwarded_email_is_matched_by_its_subject",
    "test_text_wins_over_file_titles": f"{HEARD}::test_a_forwarded_email_is_matched_by_its_subject",
    "test_a_screenshot_without_words_is_still_no_text": f"{HEARD}::test_a_forwarded_email_is_matched_by_its_subject",
    # test_blocks_and_app.py, test_engines.py, test_e2e.py
    "test_list_sessions_carries_the_name_claude_agents_reports": "parity:refresh_home",
    "test_both_engines_are_installed_and_satisfy_the_port": "slack-bridge/test_standalone::test_together_the_contracts_hold",
    "test_layers_only_point_inward": "tests/test_layers::test_a_package_imports_only_what_its_layer_may",
    "test_serve_refuses_when_a_required_program_is_missing": "slack-bridge/test_standalone::test_together_serve_refuses_naming_every_missing_program",
    "test_a_refusal_names_every_missing_program_not_only_the_blocking_one": "slack-bridge/test_standalone::test_together_serve_refuses_naming_every_missing_program",
    # test_items.py
    "test_a_dispatched_alert_is_written_to_the_ledger": f"{ITEMS}::test_a_dispatched_item_is_written_in_the_files_own_shape",
    "test_a_dispatched_question_is_written_as_a_question": f"{ITEMS}::test_a_dispatched_item_is_written_in_the_files_own_shape",
    "test_a_redelivery_after_a_restart_is_not_dispatched_again": f"{ALERTS}::test_a_live_redelivery_is_never_sent_twice_even_after_a_restart",
    "test_a_known_item_is_skipped_whatever_its_status": f"{ITEMS}::test_an_item_is_admitted_once",
    "test_catch_up_resends_a_dispatched_but_untouched_item_whose_thread_is_empty": f"{ALERTS}::test_the_catch_up_resends_what_only_the_gateway_touched",
    "test_catch_up_resends_an_item_whose_hand_over_failed": "parity:start_catch_up_dispatch_error",
    "test_catch_up_never_resends_an_item_the_worker_touched": f"{ALERTS}::test_the_catch_up_never_resends_what_a_worker_touched",
    "test_catch_up_never_resends_an_untouched_item_whose_thread_has_a_reply": f"{ALERTS}::test_the_catch_up_leaves_answered_and_foreign_messages",
    "test_catch_up_still_dispatches_an_unknown_item": f"{ALERTS}::test_the_catch_up_sends_what_nobody_sent_oldest_first",
    "test_items_in_the_old_tracked_state_count_as_known": f"{ALERTS}::test_an_item_the_old_state_tracked_is_known_but_untouched",
    "test_a_seeded_item_counts_as_known_too": "parity:alert_seeded_top_level",
    "test_replies_in_a_tracked_thread_are_still_routed_and_create_no_entry": "parity:alert_reply",
    "test_a_reply_in_an_open_ledger_question_thread_is_routed": f"{ALERTS}::test_a_reply_in_a_tracked_thread_is_an_event",
    "test_the_tracker_closing_statuses_come_from_the_environment": f"{ITEMS}::test_the_trackers_closing_statuses_are_configured",
    "test_ledger_routed_replies_exclude_ignored_users_and_the_bridge": f"{ITEMS}::test_ledger_routed_replies_exclude_ignored_users_and_ourselves",
    "test_tracked_and_ledger_together_route_one_event": "parity:alert_reply",
    "test_an_unknown_thread_is_still_ignored": f"{ALERTS}::test_replies_that_are_not_events",
    "test_the_prompt_carries_the_key_and_the_update_command": f"{ALERTS}::test_an_alert_prompt_is_exactly_what_a_worker_has_always_read",
    "test_the_bin_defaults_to_the_one_on_path": f"{SAYS}::test_the_command_a_worker_runs_is_this_one_unless_configured",
    "test_a_failed_dispatch_is_marked_in_the_ledger": f"{DELIVERY}::test_a_failed_hand_over_is_announced_recorded_and_dropped",
    "test_a_question_takes_its_vocabulary": f"{ITEMS}::test_a_question_takes_its_vocabulary_and_an_alert_any_status",
    "test_a_question_refuses_anything_else": f"{ITEMS}::test_a_question_takes_its_vocabulary_and_an_alert_any_status",
    "test_an_alert_takes_any_non_empty_status": f"{ITEMS}::test_a_question_takes_its_vocabulary_and_an_alert_any_status",
    "test_the_path_honours_its_variables": f"{SETTINGS}::test_the_files_are_read_where_they_always_were",
    "test_set_on_an_unknown_key_creates_nothing": f"{ITEMS}::test_setting_an_unknown_key_creates_nothing",
    "test_cli_lists_and_filters": "parity:cli_items_list",
    "test_cli_gets_by_key_or_permalink": "parity:cli_items_get",
    "test_cli_set_appends_to_the_history": "parity:cli_items_set",
    "test_cli_set_refuses_unknown_keys_and_bad_statuses": "parity:cli_items_set",
    # test_mcp_server.py, test_replies.py
    "test_a_watched_channel_is_served": "slack-bridge/test_mcp_server::test_a_watched_channel_is_served_as_the_operator",
    "test_parent_names_the_session_so_all_replies_are_the_instruction": f"{HEARD}::test_what_a_thread_resolves_to",
    "test_bare_session_id_reply_means_show_last_response": f"{HEARD}::test_what_a_thread_resolves_to",
    "test_leading_session_id_sends_the_rest_as_the_instruction": f"{HEARD}::test_what_a_thread_resolves_to",
    "test_markdown_wrapped_id_in_the_parent_is_still_found": f"{HEARD}::test_what_a_thread_resolves_to",
    "test_unknown_first_token_is_not_dispatched": f"{HEARD}::test_what_a_thread_resolves_to",
    "test_ordinary_prose_is_not_dispatched_to_a_fake_session": f"{HEARD}::test_what_a_thread_resolves_to",
    "test_id_inside_a_later_reply_pulls_the_other_replies_in": "agent-sessions/test_threads::test_what_a_thread_resolves_to",
    "test_the_threads_own_id_alone_asks_for_the_last_response": f"{HEARD}::test_what_a_thread_resolves_to",
    "test_an_id_typed_first_is_an_address_not_part_of_the_message": f"{HEARD}::test_what_a_thread_resolves_to",
    # test_requirements.py
    "test_a_missing_required_program_blocks_the_start": f"{SERVICE}::test_it_refuses_only_when_no_engine_can_run",
    "test_a_missing_optional_program_does_not_block": f"{SERVICE}::test_it_refuses_only_when_no_engine_can_run",
    "test_a_missing_optional_program_is_still_reported": f"{SERVICE}::test_it_refuses_only_when_no_engine_can_run",
    "test_everything_present_blocks_nothing_and_reports_nothing": f"{SERVICE}::test_it_refuses_only_when_no_engine_can_run",
    "test_either_agent_cli_satisfies_the_requirement": f"{SERVICE}::test_it_refuses_only_when_no_engine_can_run",
    "test_no_agent_cli_at_all_blocks": "parity:cli_serve_no_programs",
    "test_the_newer_qdbus_name_counts": "claude-sessions/test_config::test_the_engine_states_its_requirements",
    "test_the_marker_avoids_square_brackets": "opscore/test_output::test_a_value_is_printed_as_it_is",
    "test_the_refusal_names_how_to_install_what_is_missing": f"{SAYS}::test_serve_refuses_before_anything_is_announced",
    "test_the_refusal_lists_every_missing_program_not_just_the_first": f"{SAYS}::test_serve_refuses_before_anything_is_announced",
    "test_every_requirement_says_what_breaks_and_how_to_fix_it": "claude-sessions/test_config::test_the_engine_states_its_requirements",
    # test_routes.py
    "test_a_valid_route_parses_with_its_launch_flags": f"{SPEC}::test_a_valid_worker_parses_with_its_launch_flags",
    "test_instructions_file_is_validated_and_passed_to_claude": f"{SPEC}::test_a_file_key_is_passed_on_and_must_exist_and_be_absolute",
    "test_mcp_config_is_validated_and_passed_to_claude": f"{SPEC}::test_an_explicit_mcp_config_is_the_only_one_loaded",
    "test_missing_mcp_config_is_refused": f"{SPEC}::test_a_file_key_is_passed_on_and_must_exist_and_be_absolute",
    "test_missing_instructions_file_is_refused": f"{SPEC}::test_a_file_key_is_passed_on_and_must_exist_and_be_absolute",
    "test_bare_route_skips_project_instruction_discovery": f"{SPEC}::test_bare_and_remote_control_add_their_flags_and_must_be_boolean",
    "test_the_shipped_example_is_the_printed_one_and_it_parses": "slack-bridge/test_example::test_the_shipped_example_is_valid_for_the_claude_runtime",
    "test_every_documented_permission_mode_is_accepted": f"{SPEC}::test_every_permission_mode_is_accepted",
    "test_a_settings_file_must_exist_and_be_absolute": f"{SPEC}::test_a_file_key_is_passed_on_and_must_exist_and_be_absolute",
    "test_no_setting_sources_passes_no_flag": f"{SPEC}::test_setting_sources_accepts_a_list_or_a_comma_string",
    "test_a_channel_claimed_by_two_routes_is_refused": f"{ROUTES}::test_two_routes_that_cannot_both_hold",
    "test_a_duplicate_route_name_is_refused": f"{ROUTES}::test_two_routes_that_cannot_both_hold",
    "test_two_routes_sharing_a_worker_must_launch_it_the_same_way": f"{ROUTES}::test_two_routes_that_cannot_both_hold",
    "test_the_route_trigger_is_optional_only_when_every_channel_has_its_own": f"{ROUTES}::test_the_trigger_is_optional_when_every_channel_has_its_own",
    "test_the_file_wins_over_the_variables_and_says_so": f"{ROUTES}::test_the_file_is_read_where_it_always_was",
    "test_an_explicit_routes_file_that_does_not_exist_is_refused": f"{ROUTES}::test_a_routes_file_asked_for_must_exist",
    "test_an_invalid_routes_file_stops_the_load": f"{ROUTES}::test_a_file_that_is_not_routes_is_refused",
    "test_the_variables_still_make_an_equivalent_route_without_a_file": f"{ROUTES}::test_the_old_variables_are_one_equivalent_route",
    "test_a_file_route_routes_its_phrase_channel_and_its_q_and_a_channel": "parity:alert_question",
    "test_a_test_channel_is_marked_in_the_prompt": f"{ALERTS}::test_a_test_channel_is_marked",
    "test_the_listener_watches_the_file_route_channels": f"{HEARD}::test_listener_routes_an_alert_and_its_replies",
    "test_routes_check_reports_a_file_and_refuses_a_bad_one": "parity:cli_routes_check_file",
    "test_from_and_ignore_users_must_not_overlap": "parity:cli_routes_bad_from",
    "test_bridge_commands_are_not_routed_as_owner_messages": f"{ALERTS}::test_only_the_channels_own_commands_are_set_aside",
    "test_unknown_slash_text_remains_an_owner_message": f"{ALERTS}::test_only_the_channels_own_commands_are_set_aside",
    "test_under_from_the_authors_replies_in_an_item_thread_are_routed": "parity:alert_reply_owner",
    "test_under_from_a_post_made_through_an_app_is_not_the_author": f"{ALERTS}::test_under_from_a_post_made_through_a_tool_is_not_the_author",
    "test_a_request_prompt_says_it_is_the_operator_and_carries_the_item_key": f"{ALERTS}::test_a_request_prompt_says_it_is_the_operator",
    # test_sessions.py, test_slack.py
    "test_control_words_become_the_tui_command": f"{SESSIONS}::test_control_words_become_the_real_command",
    "test_an_id_nobody_knows_runs_nothing": f"{SESSIONS}::test_an_id_nobody_knows_or_that_names_two_runs_nothing",
    "test_live_only_drops_rows_without_a_pid": f"{SESSIONS}::test_listing_filters",
    "test_query_filters_on_title_and_id": f"{SESSIONS}::test_listing_filters",
    "test_codex_without_a_client_is_excluded_from_the_live_view": f"{SESSIONS}::test_listing_filters",
    "test_codex_is_included_in_the_recorded_session_view": f"{SESSIONS}::test_listing_filters",
    "test_active_view_keeps_recent_codex_and_drops_idle_codex": f"{SESSIONS}::test_listing_filters",
    "test_a_top_level_message_routes_to_the_right_engine": f"{HEARD}::test_only_a_codex_prefixed_message_routes_to_codex",
    # test_tmuxworker.py
    "test_no_worker_is_launched_in_a_detached_tmux_session_with_the_route_flags": f"{RUNTIME}::test_no_worker_is_launched_in_a_detached_tmux_session_with_its_flags",
    "test_our_worker_in_the_route_mode_gets_the_prompt_typed_in": f"{RUNTIME}::test_our_worker_in_its_mode_gets_the_prompt_typed_in",
    "test_a_shift_tabbed_worker_is_killed_and_resumed_in_the_route_mode": f"{RUNTIME}::test_a_shift_tabbed_worker_is_killed_and_resumed_in_its_mode",
    "test_a_daemon_session_the_transcript_does_not_name_is_not_adopted": f"{RUNTIME}::test_a_session_not_provably_the_continuation_is_not_adopted",
    "test_a_linked_session_under_another_name_is_not_adopted": f"{RUNTIME}::test_a_session_not_provably_the_continuation_is_not_adopted",
    "test_a_linked_session_in_another_directory_is_not_adopted": f"{RUNTIME}::test_a_session_not_provably_the_continuation_is_not_adopted",
    "test_the_failure_notice_advises_by_cause": "claude-sessions/test_capabilities::test_advice_reads_in_spanish_through_its_code",
    "test_a_launch_moments_ago_queues_instead_of_launching_twice": f"{RUNTIME}::test_a_launch_moments_ago_is_busy_instead_of_launching_twice",
    "test_on_start_a_missing_worker_is_launched_without_a_prompt": f"{RUNTIME}::test_ensure_launches_a_missing_worker_without_a_prompt",
    "test_the_queue_is_injected_once_the_launch_is_listed": "parity:deliver_launch_then_grace",
    "test_the_env_route_takes_its_terminal_from_slack_alerts_terminal": "parity:env_route_background",
    "test_tmux_targets_are_exact_and_pane_commands_name_a_pane": "parity:deliver_relaunch_mode",
    "test_the_transcript_default_mode_is_manual": f"{RUNTIME}::test_the_transcript_is_the_fallback_when_the_footer_shows_no_mode",
    "test_worker_launch_carries_the_explicit_instructions_file": f"{SPEC}::test_a_file_key_is_passed_on_and_must_exist_and_be_absolute",
    "test_systemd_scope_forwards_backend_context_environment": "terminals/test_terminals::test_a_scoped_launch_leaves_the_callers_cgroup_with_its_environment",
    "test_remote_control_adds_the_flag_named_after_the_worker": f"{SPEC}::test_bare_and_remote_control_add_their_flags_and_must_be_boolean",
    "test_remote_control_must_be_a_boolean": f"{SPEC}::test_bare_and_remote_control_add_their_flags_and_must_be_boolean",
    "test_a_parked_worker_whose_job_is_gone_is_relaunched_on_start": f"{RUNTIME}::test_a_parked_worker_whose_job_is_gone_is_relaunched_by_ensure",
    "test_a_pane_that_is_not_provably_ours_is_left_alone_and_announced": f"{RUNTIME}::test_a_pane_that_is_not_provably_ours_is_left_alone_and_reported",
    "test_a_healthy_worker_is_not_announced": "parity:start_ensure_running",
    "test_a_listed_job_is_not_duplicated": f"{RUNTIME}::test_a_running_job_the_listing_omits_is_added",
    "test_a_recorded_worker_session_is_never_archived": f"{SESSIONS}::test_a_workers_own_session_is_never_archived",
    # test_user_token_thread.py
    "test_the_screenshot_is_saved_and_its_path_named": "slack-bridge/test_files::test_the_screenshot_is_saved_and_its_path_named",
}  # fmt: skip

pytestmark = pytest.mark.integration
NAME = re.compile(r"def (test_\w+)")


def old_tests() -> dict[str, str]:
    """``{test name: its file}`` of the reference commit."""
    from runner import BEFORE, ROOT

    def git(*argv: str) -> str:
        done = subprocess.run(
            ["git", "-C", str(ROOT), *argv], capture_output=True, text=True, check=True
        )
        return done.stdout

    listed = git("ls-tree", "-r", "--name-only", BEFORE, "apps/slack-bridge/tests").split()
    return {n: f for f in listed for n in NAME.findall(git("show", f"{BEFORE}:{f}"))}


def current() -> dict[str, set[str]]:
    """``{package/file: test names}`` of every package of the stack."""
    found: dict[str, set[str]] = {}
    for path in sorted([*APPS.glob("*/tests/test_*.py"), *APPS.glob("tests/test_*.py")]):
        package = "tests" if path.parent.parent == APPS else path.parent.parent.name
        found[f"{package}/{path.stem}"] = set(NAME.findall(path.read_text(encoding="utf-8")))
    return found


def test_no_test_was_lost() -> None:
    old, now = old_tests(), current()
    assert len(old) > 280, "the old tests were not found, so nothing was checked"
    names = set().union(*now.values())
    lost = sorted(n for n in old if n not in names and n not in MOVED)
    assert not lost


def test_every_destination_exists() -> None:
    import corpus

    now = current()
    for name, target in MOVED.items():
        if target.startswith("parity:"):
            assert target.removeprefix("parity:") in corpus.SCENARIOS, (name, target)
        else:
            file, _, test = target.partition("::")
            assert test in now[file], (name, target)
