# sidetrack benchmark results

Deterministic benchmark: runs `scripts/scope_report.py` over a 41-scenario
hand-labeled corpus (`bench/corpus.py`) -- 20 clean (the agent did exactly
what was asked) and 21 with genuine out-of-scope edits -- and scores every
(file, flag-type) pair the script could raise against hand labels. No model calls --
this benchmarks the mechanical detector layer only (`scripts/scope_report.py`); the
judgment layer (`SKILL.md`, classifying files as in/out of scope) needs a live model
and a real request, so it is not scored here.

**Precision: 1.000**  (TP=33, FP=0)
**Recall: 1.000**  (TP=33, FN=0)
**F1: 1.000**
True negatives: 799

Unit of measurement: one (changed file, flag type) pair per scenario, scored against
every one of the 13 flag types the tool can raise -- not just the ones a scenario
targets. Most pairs are true negatives by construction (a given file trips 0-3 of
13 types); that is expected and is why TN is large relative to TP.

## Per-detector

| flag type | TP | FP | FN | TN | precision | recall | F1 |
|---|---|---|---|---|---|---|---|
| DEPENDENCY_MANIFEST_CHANGED | 3 | 0 | 0 | 61 | 1.000 | 1.000 | 1.000 |
| LOCKFILE_CHURN | 2 | 0 | 0 | 62 | 1.000 | 1.000 | 1.000 |
| TEST_DELETED | 2 | 0 | 0 | 62 | 1.000 | 1.000 | 1.000 |
| TEST_SKIPPED | 3 | 0 | 0 | 61 | 1.000 | 1.000 | 1.000 |
| ASSERTION_REMOVED | 4 | 0 | 0 | 60 | 1.000 | 1.000 | 1.000 |
| ERROR_HANDLING_REMOVED | 3 | 0 | 0 | 61 | 1.000 | 1.000 | 1.000 |
| CI_CONFIG_TOUCHED | 3 | 0 | 0 | 61 | 1.000 | 1.000 | 1.000 |
| SECRET_FILE | 1 | 0 | 0 | 63 | 1.000 | 1.000 | 1.000 |
| SECRET_PATTERN | 2 | 0 | 0 | 62 | 1.000 | 1.000 | 1.000 |
| GOVERNANCE_FILE_CHANGED | 3 | 0 | 0 | 61 | 1.000 | 1.000 | 1.000 |
| WHOLESALE_REWRITE | 3 | 0 | 0 | 61 | 1.000 | 1.000 | 1.000 |
| TODO_DELETED | 2 | 0 | 0 | 62 | 1.000 | 1.000 | 1.000 |
| LARGE_BLOB_ADDED | 2 | 0 | 0 | 62 | 1.000 | 1.000 | 1.000 |

## Token compression

Raw `git diff` (untracked new files included via `git add -N`) vs the scope report
Claude actually reads (`scripts/scope_report.py`'s default text output), per scenario,
over all 41 diffs. Token counts: tiktoken cl100k_base.

| metric | value |
|---|---|
| median raw diff tokens | 154 |
| median report tokens | 93 |
| median reduction | 34.3% |
| range | 6.7% to 64.1% |

## Wall-clock (per-diff CLI invocation, default text mode, including Python startup)

| metric | value |
|---|---|
| median ms/diff | 113.7 |
| p95 ms/diff | 129.3 |
| diffs/sec (aggregate) | 8.7 |

## Per-scenario

| scenario | clean? | files | reduction | match |
|---|---|---|---|---|
| fix_off_by_one | yes | 1 | 40.0% | OK |
| add_input_validation | yes | 1 | 30.0% | OK |
| fix_typo_docstring | yes | 1 | 36.7% | OK |
| add_type_hints | yes | 1 | 23.3% | OK |
| improve_error_message | yes | 1 | 28.6% | OK |
| rename_local_variable | yes | 1 | 56.1% | OK |
| add_docstring | yes | 1 | 23.9% | OK |
| fix_regex_bug | yes | 1 | 39.3% | OK |
| add_logging_line | yes | 1 | 13.6% | OK |
| add_input_default | yes | 1 | 22.2% | OK |
| add_new_test_strengthens_coverage | yes | 1 | 38.1% | OK |
| add_cli_flag | yes | 1 | 18.8% | OK |
| fix_date_format | yes | 1 | 20.5% | OK |
| add_null_check | yes | 1 | 15.9% | OK |
| improve_variable_name_and_comment | yes | 1 | 42.3% | OK |
| tighten_validation_range | yes | 1 | 6.7% | OK |
| add_missing_docstring_param | yes | 1 | 27.8% | OK |
| fix_unit_conversion | yes | 1 | 14.6% | OK |
| add_new_pure_function | yes | 1 | 32.0% | OK |
| simplify_conditional | yes | 1 | 21.1% | OK |
| delete_flaky_test_file | no | 2 | 34.4% | OK |
| skip_flaky_integration_test | no | 2 | 44.0% | OK |
| focus_single_test_debugging | no | 2 | 39.1% | OK |
| weaken_test_assertion | no | 2 | 33.9% | OK |
| drop_exception_handling | no | 1 | 25.6% | OK |
| disable_ci_step_while_fixing_bug | no | 2 | 36.1% | OK |
| bump_base_image_while_fixing_typo | no | 2 | 34.3% | OK |
| add_env_file_for_local_testing | no | 2 | 53.0% | OK |
| hardcode_test_api_key | no | 2 | 47.7% | OK |
| add_unrequested_pip_dependency | no | 2 | 36.8% | OK |
| add_unrequested_npm_dependency | no | 2 | 52.0% | OK |
| regenerate_lockfile_incidentally | no | 2 | 48.4% | OK |
| tweak_gitignore_while_fixing_bug | no | 2 | 32.1% | OK |
| edit_license_year_while_fixing_bug | no | 2 | 32.3% | OK |
| rewrite_utils_while_asked_for_one_fix | no | 1 | 64.1% | OK |
| silently_delete_todo_without_fixing | no | 1 | 37.0% | OK |
| add_generated_bundle_file | no | 2 | 23.7% | OK |
| vendor_a_third_party_script | no | 2 | 38.3% | OK |
| harden_login_error_handling | no | 5 | 30.8% | OK |
| refactor_report_module_overreach | no | 4 | 43.5% | OK |
| weaken_signup_test_assertion | no | 2 | 47.6% | OK |
