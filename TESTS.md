# Tests

This file documents every automated test in the suite, grouped by module, with
a plain-language description of what each one verifies.

**Maintenance rule:** whenever a test is added, removed, or renamed, update this
file in the same change so it stays an accurate map of the suite.

Run everything with:

```bash
.venv/bin/python -m pytest -q
```

Tests marked **[ffmpeg]** actually run `ffmpeg`/`ffprobe` against short clips
generated on the fly (see `tests/conftest.py`); they auto-skip if those binaries
aren't on `PATH`. All other tests are pure and need no external tools or network
(OpenRouter calls are exercised through an in-memory mock transport).

**Total: 259 tests (plus 12 skipped placeholders).**

---

## tests/test_config.py — settings & model-list cache (10, +3 skipped)

Covers the on-disk model cache that keeps the Settings dropdowns populated
between sessions.

- **test_slim_models_keeps_only_needed_fields** — the cache trims each model down
  to just `id`, `pricing.prompt`, and `architecture.input_modalities` (the fields
  the dropdowns and filters use), discarding the rest.
- **test_slim_models_skips_entries_without_id** — models with no `id` are dropped
  rather than cached as junk.
- **test_cache_round_trips** — saving models then loading them back returns the
  same models.
- **test_load_cached_models_returns_empty_when_missing** — loading a cache file
  that doesn't exist returns an empty list instead of erroring.
- **test_settings_default_marketplace_is_envato** — a fresh install starts in
  Envato mode.
- **test_marketplace_round_trips_through_save_and_load** — the chosen marketplace
  survives a restart.
- **test_settings_default_excluded_keywords_is_empty** — no keywords are filtered
  out by default.
- **test_excluded_keywords_round_trip_through_save_and_load** — the
  excluded-keyword list survives a restart.
- **test_resolve_section_errors_when_model_missing** — *(skipped, not written yet)* an AI step with no model
  gives a "set a model" message.
- **test_resolve_section_errors_when_key_missing** — *(skipped, not written yet)* an AI step with no API key
  gives a "set the key" message.
- **test_resolve_section_returns_model_and_key_when_valid** — *(skipped, not written yet)* a configured step
  returns its model and key.
- **test_app_data_folder_is_not_the_real_one_during_tests** — tests use a
  throwaway folder, never your real library or settings.
- **test_load_uses_defaults_when_settings_file_is_damaged** — an unreadable
  settings file falls back to defaults instead of stopping the app from opening.

---

## tests/test_ffmpeg.py — ffprobe parsing, command builders, real runs (28)

### ffprobe JSON parsing (pure)

- **test_parse_probe_reads_video_codec_and_size** — pulls codec name, width, and
  height out of ffprobe's JSON.
- **test_parse_probe_reads_duration_as_float** — reads the clip duration as a
  number.
- **test_parse_probe_detects_audio_track_present** — reports `has_audio=True` when
  an audio stream exists.
- **test_parse_probe_detects_audio_track_absent** — reports `has_audio=False` when
  there's no audio stream.
- **test_parse_probe_reads_hevc_codec** — recognizes an HEVC (H265) video stream.
- **test_parse_probe_raises_when_no_video_stream** — raises a clear error if the
  file has no video stream at all.
- **test_parse_probe_falls_back_to_stream_duration** — if the container has no
  duration, it falls back to the video stream's duration.

### Command builders (pure)

- **test_thumbnail_command_seeks_before_input** — the thumbnail command puts `-ss`
  before `-i` (fast seek to the wanted frame).
- **test_thumbnail_command_scales_to_720_and_grabs_one_frame** — thumbnails are
  scaled to 720p and only one frame is grabbed.
- **test_convert_command_uses_h264_crf18_and_drops_audio** — the H265→H264 convert
  command uses libx264 at CRF 18 and strips audio (`-an`).
- **test_strip_audio_command_copies_video_and_drops_audio** — the strip-audio
  command copies the video stream untouched and drops audio (no re-encode).
- **test_thumbnail_positions_are_four_spread_through_the_clip** — there are exactly
  four thumbnail positions, all strictly between the start and end of the clip.

### Real ffmpeg runs **[ffmpeg]**

- **test_probe_real_h264_clip_with_audio** — probing a real H264+audio clip reports
  the right codec, audio present, and ~correct duration.
- **test_probe_real_hevc_clip_without_audio** — probing a real HEVC silent clip
  reports HEVC and no audio.
- **test_probe_raises_on_missing_file** — probing a path that doesn't exist raises
  a clear error.
- **test_generate_thumbnails_creates_four_png_files** — generates four non-empty
  PNG thumbnails from a real clip.
- **test_generate_thumbnails_are_720_high** — the generated thumbnails are 720px
  tall.
- **test_convert_produces_h264_without_audio** — converting a real HEVC clip yields
  an H264 file with no audio.
- **test_strip_audio_removes_audio_and_keeps_h264** — stripping audio from a real
  H264+audio clip removes the audio while leaving the video as H264.
- **test_convert_leaves_no_output_or_temp_on_failure** — a failed conversion leaves
  neither a partial output file nor a leftover temp file (atomic write).
- **test_terminate_all_is_a_noop_when_nothing_running** — calling the shutdown
  process-killer with nothing running doesn't error.
- **test_parse_progress_reports_the_fraction_complete** — progress is read from
  ffmpeg's output.
- **test_parse_progress_never_exceeds_one** — progress stops at 100%.
- **test_parse_progress_ignores_other_lines** — unrelated output is ignored.
- **test_parse_progress_none_when_duration_is_unknown** — no percentage is shown
  without a known length.
- **test_convert_reports_progress_up_to_completion** **[ffmpeg]** — a real
  conversion reports progress to the end.
- **test_monitored_failure_includes_ffmpegs_message** **[ffmpeg]** — a failed
  conversion still explains why.
- **test_cancelled_conversion_leaves_no_files** **[ffmpeg]** — cancelling leaves
  no partial file.

---

## tests/test_library.py — local persistence of AI fields (12)

Covers saving/reloading generated text fields keyed by filename.

- **test_lookup_returns_none_for_unseen_filename** — an unknown filename returns
  nothing.
- **test_record_then_lookup_round_trips** — recording fields for a filename and
  looking them up returns them.
- **test_data_persists_across_instances** — data written by one `Library` instance
  is readable by a fresh instance (survives app restart).
- **test_item_fields_captures_ai_fields_only** — only the AI text fields
  (description, title, title candidates, tags, category) are captured — not
  thumbnails or stats.
- **test_apply_fields_restores_values** — restoring stored fields onto an item sets
  its values back.
- **test_apply_fields_sets_tagged_stage_when_tags_present** — an item restored with
  tags is marked as at the "tagged" stage.
- **test_apply_fields_sets_described_stage_when_only_description** — an item
  restored with only a description is marked at the "described" stage.
- **test_has_data_false_for_all_empty** — an all-empty field set is treated as
  "nothing to save".
- **test_has_data_true_when_any_field_present** — any non-empty field counts as
  worth saving.
- **test_saving_after_damage_keeps_the_damaged_original** — if the library file is
  damaged, it is kept as a backup rather than overwritten by the next save.
- **test_apply_fields_restores_export_dates** — when and where a clip was exported
  survives a restart.
- **test_apply_fields_without_export_dates_keeps_the_existing_ones** — importing a
  CSV doesn't erase export dates.

---

## tests/test_openrouter.py — AI client: prompts, parsing, HTTP (49)

### Prompt builders (pure)

- **test_describe_messages_include_each_image_as_image_url** — the vision request
  includes every thumbnail as an `image_url` entry.
- **test_describe_messages_lead_with_a_text_instruction** — the vision request
  starts with a text instruction before the images.
- **test_titles_messages_request_the_configured_count** — the titles prompt asks
  for the configured number of titles and includes the description.
- **test_tags_messages_request_the_configured_count** — the tags prompt asks for
  the configured number (45) of keywords.
- **test_category_messages_list_the_allowed_categories** — the category prompt
  lists the allowed Envato categories.

### Custom prompt templates (pure)

- **test_titles_messages_use_custom_prompt_with_placeholders** — a custom titles
  prompt has its `{count}` and `{description}` placeholders filled in.
- **test_tags_messages_use_custom_prompt_with_placeholders** — a custom tags prompt
  has its `{count}`, `{title}`, and `{description}` placeholders filled in.
- **test_describe_messages_use_custom_instruction** — a custom description prompt
  replaces the default instruction text.
- **test_custom_prompt_with_stray_braces_does_not_crash** — unknown `{tokens}` in a
  custom prompt are left as-is rather than causing an error.

### Response parsing (pure)

- **test_parse_titles_reads_a_json_array** — parses titles from a JSON array.
- **test_parse_titles_reads_a_fenced_json_array** — parses titles from a JSON array
  wrapped in a ```` ```json ```` code fence.
- **test_parse_titles_falls_back_to_numbered_lines** — if not JSON, parses a
  numbered list of titles.
- **test_parse_titles_strips_bullets_and_quotes** — strips leading bullets and
  surrounding quotes from title lines.
- **test_parse_tags_splits_and_trims** — splits a comma-separated line into trimmed
  keywords.
- **test_parse_tags_removes_duplicates_case_insensitively** — collapses duplicate
  keywords ignoring case.
- **test_parse_tags_strips_a_code_fence** — removes a surrounding code fence before
  splitting tags.
- **test_parse_category_exact_match** — accepts an exact category name.
- **test_parse_category_is_case_insensitive** — matches a category regardless of
  case.
- **test_parse_category_finds_name_inside_a_sentence** — extracts a valid category
  even when the model wraps it in a sentence.
- **test_parse_category_raises_on_unknown** — raises if the model returns a
  category not on the allowed list.
- **test_encode_image_produces_a_png_data_url** — encodes an image file into a
  base64 `data:image/png;base64,...` URL that round-trips back to the bytes.

### HTTP boundary (mocked transport, no network)

- **test_chat_returns_text_and_cost** — a chat call returns the model's text and
  the charged cost from `usage.cost`.
- **test_chat_sends_bearer_auth_header** — the request sends `Authorization:
  Bearer <key>`.
- **test_chat_raises_on_error_status** — a non-200 response raises an error that
  includes the API's message.
- **test_chat_without_key_raises_before_request** — calling with no API key errors
  before any network request is made.
- **test_list_models_returns_the_data_array** — listing models returns the `data`
  array from the response.
- **test_titles_call_parses_json_array_from_response** — the end-to-end titles call
  parses a JSON array from the mocked response.
- **test_tags_call_parses_comma_list_from_response** — the end-to-end tags call
  parses a comma-separated list from the mocked response.
- **test_categorize_call_matches_allowed_category** — the end-to-end categorize
  call returns a valid category.

### Keyword limit (pure)

- **test_tags_over_limit_zero_within_limit** — 45 keywords, and exactly the hard
  limit (50), count as zero over the limit.
- **test_tags_over_limit_counts_excess_above_fifty** — 53 keywords reports 3 over
  the limit.

### Model-list filtering (pure)

- **test_is_free_model_by_zero_prompt_price** — a model is "free" only when its
  prompt price is zero.
- **test_supports_text_excludes_generators** — a text model outputs text and isn't
  an image or audio generator.
- **test_supports_vision_needs_image_in_and_text_out** — vision means it accepts
  image input and replies with text.
- **test_supports_vision_excludes_image_generators** — a model that takes an image
  but outputs an image is a generator, not recognition.
- **test_filter_models_free_only** — the free filter keeps only zero-price models.
- **test_filter_models_paid_only** — the paid filter keeps only priced models.
- **test_filter_models_vision_keeps_both_prices_excludes_generators** — the vision
  filter keeps vision models at any price but drops generators.
- **test_filter_models_text_excludes_image_generators** — the text filter keeps
  text models and drops image/audio generators.
- **test_filter_tags_removes_exact_matches_case_insensitively** — excluded
  keywords are dropped whatever their capitalization.
- **test_filter_tags_preserves_order_of_kept_keywords** — the remaining keywords
  stay in order.
- **test_filter_tags_keeps_keywords_that_only_contain_a_blocked_word** — excluding
  "4K" keeps "4K drone shot".
- **test_filter_tags_is_a_noop_with_an_empty_blocklist** — nothing is removed when
  the list is empty.
- **test_chat_retries_when_rate_limited** — a rate-limited request is tried again.
- **test_chat_gives_up_after_the_last_retry** — it stops with an error after the
  last attempt.
- **test_chat_waits_as_long_as_the_server_asks** — the server's requested wait is
  respected.
- **test_chat_stops_waiting_when_the_app_is_closing** — a retry wait doesn't hold
  up quitting.
- **test_chat_raises_when_the_answer_is_empty** — an empty AI answer is reported
  as an error.
- **test_parse_tags_splits_one_keyword_per_line** — keywords listed one per line
  are counted separately.

---

## tests/test_csv_export.py — Envato & Shutterstock CSV writers (24)

- **test_columns_match_the_envato_header_in_order** — the first seven columns and
  the last column are exactly right, and there are 25 columns total.
- **test_build_row_maps_pipeline_fields** — Title, Description, Keywords, and
  Category come from the item's pipeline fields.
- **test_build_row_description_falls_back_to_title_when_empty** — when a clip has
  no description, the Description column uses the title instead of being blank.
- **test_build_row_uses_fixed_prices** — single-use price is 11 and multi-use is 22.
- **test_missing_fields_empty_for_complete_item** — a fully-filled clip reports no
  missing fields.
- **test_missing_fields_lists_each_empty_field** — an empty clip reports Title,
  Description, Keywords, and Category as missing (drives the export warning).
- **test_build_row_filename_is_original_when_not_processed** — Filename is the
  original name when the clip wasn't converted/stripped.
- **test_build_row_filename_is_processed_output_when_present** — Filename is the
  processed output name (e.g. the `.mov`) when there is one.
- **test_build_row_leaves_other_columns_blank** — all non-pipeline columns (Color,
  Pace, Setting, Location, Releases, …) are blank.
- **test_write_csv_round_trips_with_quoted_keywords** — a written CSV reads back
  correctly, keeping comma-containing keywords in a single cell.
- **test_write_csv_writes_header_only_for_empty_list** — exporting no items writes
  just the header row.
- **test_shutterstock_columns_match_the_template_header_in_order** — the
  Shutterstock columns match its template.
- **test_shutterstock_row_puts_the_title_in_the_description_column** —
  Shutterstock has no Title column, so the title goes in Description.
- **test_shutterstock_row_maps_keywords_into_the_keywords_column** — keywords are
  carried across.
- **test_shutterstock_row_description_column_falls_back_to_description_when_no_title** — an untitled clip uses its description.
- **test_shutterstock_row_uses_original_filename_even_when_processed** —
  Shutterstock takes H265, so it always gets the original file.
- **test_shutterstock_row_maps_envato_category_to_shutterstock** — the category is
  translated.
- **test_shutterstock_row_leaves_category_blank_when_unmapped** — categories with
  no Shutterstock equivalent (e.g. Time Lapse) are left blank.
- **test_shutterstock_row_defaults_flag_columns_to_no** — Editorial, Mature
  content, and illustration are "no".
- **test_write_csv_uses_shutterstock_columns_when_given_that_format** — the file
  uses the Shutterstock header.
- **test_shutterstock_categories_are_the_distinct_map_targets_sorted** — the
  dropdown list has no repeats and is alphabetical.
- **test_every_shutterstock_category_maps_back_to_envato** — every Shutterstock
  category can be translated back.
- **test_forbidden_shutterstock_chars_empty_for_clean_text** — ordinary text is
  accepted.
- **test_forbidden_shutterstock_chars_lists_present_chars_in_rule_order** —
  reports which of < > / & appear.

---

## tests/test_stats.py — usage stats (cost, time & ratings) (6)

- **test_summary_none_when_no_data** — asking for a model/query with no history
  returns nothing.
- **test_record_then_summary_averages** — two recorded calls average their cost and
  response time correctly.
- **test_query_types_are_tracked_separately** — description/titles/tags/category
  costs are kept per query type, not pooled.
- **test_all_summaries_lists_every_model_and_type** — the full summary lists one row
  per model+query type, sorted.
- **test_record_rating_counts_good_and_bad** — thumbs-up/down ratings accumulate as
  good/bad counts for a model+query type.
- **test_stats_persist_across_instances** — recorded stats survive an app restart.

---

## tests/test_local_vision.py — local provider stub (2, +2 skipped)

- **test_describe_stub_raises_not_implemented** — the local describe stub raises
  until a backend is wired in.
- **test_tags_stub_raises_not_implemented** — the local tagger stub raises until a
  backend is wired in.
- *(skipped)* **test_local_description_quality_vs_cloud** — placeholder for the
  future local-vs-cloud description benchmark.
- *(skipped)* **test_local_tag_quality_vs_cloud** — placeholder for the future
  local-vs-cloud tag benchmark.

---

## tests/test_queue.py — convert/strip-audio queue (10)

- **test_output_path_for_convert_is_mov** — a convert job writes to
  `converted/<name>.mov`.
- **test_output_path_for_strip_keeps_original_extension** — a strip-audio job keeps
  the original container extension in `converted/`.
- **test_process_item_without_op_raises** — processing an item with no queued
  operation raises rather than doing nothing silently.
- **test_process_item_converts_hevc_to_h264_muted** **[ffmpeg]** — processing a
  real HEVC clip produces a muted H264 output.
- **test_process_item_strips_audio_from_h264** **[ffmpeg]** — processing a real
  H264+audio clip produces an output with no audio.
- **test_output_path_avoids_a_sibling_clip_with_the_same_stem** — `clip.mp4` next
  to `clip.mov` converts to `clip_mp4.mov`, so neither overwrites the other.
- **test_existing_output_finds_a_previous_conversion** — a file converted in an
  earlier session is recognized.
- **test_existing_output_ignores_one_older_than_the_source** — an outdated
  conversion isn't reused.
- **test_existing_output_none_when_clip_needs_no_processing** — clips that need no
  processing don't look for one.
- **test_cancelled_queue_does_not_start_the_remaining_clips** **[ffmpeg]** —
  cancelling stops the queue before the next clip.

---

## tests/test_models.py — VideoItem derived properties (3)

- **test_size_mb_reports_file_size_in_megabytes** — `size_mb` divides the on-disk
  byte size by 1024² to report megabytes.
- **test_size_mb_is_none_when_file_missing** — `size_mb` returns None when the file
  can't be read (e.g. an unmounted external drive).
- **test_two_clips_with_the_same_path_are_distinct** — the same file loaded twice
  counts as two clips.

---

## tests/test_csv_import.py — reading marketplace CSVs back in (23)

- **test_detect_format_recognizes_envato_header** — an Envato CSV is identified by
  its columns.
- **test_detect_format_recognizes_shutterstock_header** — a Shutterstock CSV is
  identified by its columns.
- **test_detect_format_returns_none_for_unknown_header** — other CSVs are not
  recognized.
- **test_read_csv_raises_on_unrecognized_header** — importing an unknown CSV gives
  a clear error.
- **test_read_csv_returns_format_and_rows** — reading returns the marketplace and
  its rows.
- **test_inverse_map_lists_all_envato_sources_for_a_shutterstock_category** — the
  reverse category map lists every candidate.
- **test_resolve_category_auto_resolves_single_candidate** — a category with one
  match is translated automatically.
- **test_resolve_category_uses_choice_for_ambiguous** — a category with several
  matches uses your pick.
- **test_resolve_category_blank_for_ambiguous_without_choice** — with no pick it
  is left blank.
- **test_resolve_category_blank_for_unmapped** — unknown categories are left
  blank.
- **test_choice_returns_single_candidate_for_unambiguous_category** — picking a
  category with one match stores that match.
- **test_choice_keeps_current_envato_when_it_still_fits** — switching marketplaces
  keeps a specific pick such as Military.
- **test_choice_falls_to_first_candidate_when_current_does_not_fit** — otherwise
  the first match is used.
- **test_choice_blank_for_unmapped_category** — an unknown choice is left blank.
- **test_ambiguous_categories_omits_single_candidate_and_blank** — you are only
  asked about categories that need a decision.
- **test_item_from_envato_row_maps_all_fields** — every Envato field is read.
- **test_item_from_shutterstock_row_reverse_maps_category** — a Shutterstock row
  gets its Envato category.
- **test_item_from_shutterstock_row_leaves_title_blank_by_default** — the missing
  title is left blank.
- **test_item_from_shutterstock_row_uses_description_as_title_when_asked** — or
  filled from the description if chosen.
- **test_blank_columns_become_none** — blank cells count as missing.
- **test_envato_to_shutterstock_round_trip_preserves_clean_fields** — fields both
  marketplaces support survive a round trip.
- **test_blank_choice_keeps_a_category_shutterstock_cannot_show** — a Time Lapse
  category isn't erased in Shutterstock mode.
- **test_blank_choice_clears_a_category_shutterstock_can_show** — choosing blank
  still clears an ordinary category.

---

## tests/test_storage.py — crash-safe JSON files (6)

- **test_load_returns_empty_dict_when_missing** — a missing file is treated as
  empty.
- **test_write_then_load_round_trips** — saved data reads back the same.
- **test_damaged_file_is_kept_as_a_backup** — an unreadable file is set aside with
  its contents intact.
- **test_non_object_json_counts_as_damaged** — valid JSON of the wrong kind is
  also set aside.
- **test_failed_write_leaves_the_previous_file_intact** — a failed save doesn't
  harm the existing file.
- **test_write_keeps_the_file_permissions** — saving doesn't loosen who can read
  the file.

---

## tests/test_main_window.py — main window behaviour (offscreen) (27)

- **test_navigating_to_untitled_clip_does_not_inherit_previous_title** — a clip
  without a title doesn't show the last clip's.
- **test_generated_titles_apply_to_a_clip_that_is_not_on_screen** — AI titles land
  on the right clip after you move on.
- **test_duplicate_filename_rows_are_painted_red** — clips sharing a filename are
  highlighted.
- **test_unique_filename_rows_are_not_painted_red** — other clips are not.
- **test_title_with_forbidden_chars_is_flagged_in_shutterstock_mode** — a title
  with & is highlighted for Shutterstock.
- **test_title_with_forbidden_chars_is_not_flagged_in_envato_mode** — but not for
  Envato.
- **test_queue_selected_queues_every_selected_processable_clip** — one click
  queues all selected clips that need work.
- **test_queue_selected_skips_clips_that_need_no_processing** — clips that need no
  work are left out.
- **test_import_csv_updates_the_clip_on_screen** — importing a CSV updates the
  open clip too.
- **test_saving_settings_keeps_the_shown_clips_category** — saving Settings
  doesn't blank the open clip's category.
- **test_browsing_in_shutterstock_mode_keeps_an_unmapped_category** — viewing a
  Time Lapse clip in Shutterstock mode keeps its category.
- **test_window_reports_a_damaged_library** — you are told if the saved metadata
  couldn't be loaded.
- **test_probed_clip_picks_up_its_existing_converted_file** — re-adding a
  converted clip exports the converted filename.
- **test_queue_selected_skips_already_processed_clips** — finished clips aren't
  converted again.
- **test_filter_hides_rows_that_do_not_match** — the list filter hides other
  clips.
- **test_select_all_leaves_out_filtered_rows** — hidden clips are never acted on.
- **test_remove_selected_takes_the_clip_off_the_list** — Remove takes away only
  the selected clips.
- **test_removing_the_shown_clip_does_not_change_the_next_one** — removing the
  open clip doesn't copy its text to the next.
- **test_remove_selected_keeps_a_busy_clip** — a clip with work in progress can't
  be removed.
- **test_export_opens_the_first_problem_clip** — export jumps to the first clip
  with a problem.
- **test_export_is_not_written_while_problems_are_being_fixed** — choosing to fix
  problems writes no CSV.
- **test_export_records_the_marketplace_on_each_clip** — a successful export is
  remembered.
- **test_batch_fills_in_every_selected_clip** — batch AI completes all selected
  clips.
- **test_batch_sends_nothing_when_not_confirmed** — answering No makes no
  requests.
- **test_batch_keeps_a_title_the_user_wrote** — batch AI never replaces your own
  text.
- **test_cancelled_clip_goes_back_in_the_queue** — a cancelled conversion can be
  run again.
- **test_convert_progress_moves_the_bar** — the progress bar follows the
  conversion.

---

## tests/test_presentation.py — display text, drop filtering & list filters (26)

- **test_is_video_true_for_known_suffix** — video files are recognized.
- **test_is_video_false_for_non_video** — other files are not.
- **test_is_video_is_case_insensitive** — `.MP4` counts as `.mp4`.
- **test_split_new_paths_drops_non_video_files** — non-video files are ignored on
  drop.
- **test_split_new_paths_flags_paths_matching_an_existing_filename** — a filename
  already in the list is a duplicate.
- **test_split_new_paths_flags_repeats_within_the_same_batch** — so is one
  repeated within a drop.
- **test_duplicate_filenames_empty_when_all_unique** — unique names report no
  duplicates.
- **test_duplicate_filenames_lists_names_shared_by_more_than_one_clip** — shared
  names are listed.
- **test_row_label_shows_analyzing_before_probe** —
  a clip shows "analyzing…" until its stats are read.
- **test_row_label_marks_description_title_tags** —
  D, T, and K mark a finished description, title, and keywords.
- **test_row_label_shows_running_steps** —
  AI steps in progress are listed on the row.
- **test_row_label_marks_h265** —
  H265 clips are marked, and that mark takes priority over audio.
- **test_row_label_marks_audio_when_not_h265** —
  other clips with sound are marked "audio".
- **test_row_label_shows_convert_status_glyph** —
  queued, processing, done, and failed each show their own symbol (runs once per status).
- **test_row_label_plain_name_when_no_marks** —
  a clip with nothing to report shows just its name.
- **test_queue_summary_empty_when_nothing_queued** —
  finished clips don't count, so the queue reads "Empty".
- **test_queue_summary_counts_converts_and_strips** —
  converts and audio strips are counted separately.
- **test_tag_count_gray_below_target** —
  44 keywords shows gray.
- **test_tag_count_green_at_target** —
  exactly 45 shows green.
- **test_tag_count_amber_past_target_within_limit** —
  50, the most allowed, shows amber.
- **test_tag_count_red_and_remove_n_over_limit** —
  52 shows red and says to remove 2.
- **test_export_summary_lists_each_marketplace_and_date** — shows where and when a
  clip was exported.
- **test_export_summary_empty_when_never_exported** — shows nothing for other
  clips.
- **test_needs_metadata_filter_matches_an_incomplete_clip** — "Needs metadata"
  finds incomplete clips.
- **test_needs_processing_filter_hides_a_converted_clip** — "Needs processing"
  leaves out converted clips.
- **test_not_exported_filter_is_per_marketplace** — "Not exported" looks at the
  active marketplace only.

---

## tests/test_ui_smoke.py — refactor placeholders (0, +7 skipped)

- **test_video_list_panel_constructs** — *(skipped)* placeholder.
- **test_video_list_panel_set_rows_populates_list** — *(skipped)* placeholder.
- **test_video_list_panel_set_queue_summary_updates_label** — *(skipped)*
  placeholder.
- **test_detail_panel_constructs** — *(skipped)* placeholder.
- **test_detail_panel_show_item_populates_editors** — *(skipped)* placeholder.
- **test_detail_panel_show_none_clears_and_disables** — *(skipped)* placeholder.
- **test_detail_panel_read_into_commits_editor_text** — *(skipped)* placeholder.

---

## tests/test_batch.py — batch AI planning, pricing & running (18)

- **test_missing_steps_lists_only_empty_fields_in_order** — only empty fields are
  generated.
- **test_plan_skips_complete_clips** — finished clips are skipped.
- **test_plan_skips_clips_without_thumbnails_to_describe** — clips not analyzed
  yet are skipped.
- **test_plan_keeps_a_described_clip_without_thumbnails** — thumbnails aren't
  needed once there's a description.
- **test_plan_skips_clips_with_a_step_already_running** — busy clips are skipped.
- **test_step_counts_total_each_step_across_clips** — the confirmation's counts
  are right.
- **test_estimate_multiplies_average_cost_by_clip_count** — cost comes from your
  past average.
- **test_estimate_includes_the_category_request_with_tags** — the extra category
  request is priced in.
- **test_estimate_names_steps_without_usage_history** — steps that can't be priced
  are named.
- **test_confirmation_says_when_the_estimate_is_incomplete** — and the
  confirmation says so.
- **test_runner_takes_a_clip_through_every_step** — description, then titles, then
  tags.
- **test_runner_reports_completed_clips** — completed clips are counted.
- **test_runner_limits_how_many_clips_run_at_once** — only a few clips run
  together.
- **test_runner_continues_with_other_clips_after_a_failure** — one failure doesn't
  stop the rest.
- **test_runner_does_not_repeat_a_step_that_returned_nothing** — an empty result
  is never charged repeatedly.
- **test_cancel_starts_no_further_steps** — cancelling sends no more requests.
- **test_cancelled_batch_still_reports_that_it_ended** — a cancelled batch still
  finishes cleanly.
- **test_runner_ignores_steps_it_did_not_start** — steps you start by hand don't
  confuse the batch.

---

## tests/test_preflight.py — checks before an export (15)

- **test_ready_clip_has_no_envato_problems** — a finished clip passes for Envato.
- **test_ready_clip_has_no_shutterstock_problems** — and for Shutterstock.
- **test_too_many_keywords_blocks_the_export** — over 50 keywords must be fixed
  first.
- **test_missing_metadata_is_listed** — empty fields are named.
- **test_missing_metadata_does_not_block_the_export** — but you can export anyway.
- **test_envato_flags_an_unconverted_h265_clip** — Envato needs H265 converted.
- **test_envato_accepts_a_converted_h265_clip** — a converted clip passes.
- **test_shutterstock_accepts_h265** — Shutterstock takes H265 as is.
- **test_envato_flags_audio_that_was_not_stripped** — clips with audio are flagged
  for Envato.
- **test_envato_flags_a_clip_that_is_too_short** — Envato needs at least 5
  seconds.
- **test_envato_flags_an_unsupported_container** — Envato takes only .mov and
  .mp4.
- **test_envato_flags_a_clip_that_was_not_analyzed** — an unreadable clip is
  flagged.
- **test_shutterstock_flags_a_category_it_does_not_have** — categories like Time
  Lapse need a different pick.
- **test_shutterstock_flags_forbidden_title_characters** — < > / & are flagged.
- **test_clips_exported_under_the_same_name_are_flagged** — two rows can't share a
  filename.
