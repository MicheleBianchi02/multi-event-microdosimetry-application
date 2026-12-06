# Known bugs — ATOMIQA 3.0

Deviations of the current code from the intended behaviour documented in
[README.md](README.md). This file is the tracking list of **open** bugs.

Entries B1–B12, B15, B16 and B18–B20 were marked FIXED and re-verified against
the code on **2026-09-27** (fix confirmed, regression tests present in
`tests/`); they were removed from this list. Their full descriptions and fix
notes remain in this file's git history. The original B-numbers are kept for
the surviving entries (cross-referenced from README.md); new entries continue
at B21.

Entries B43 onward come from the full review of **2026-11-28** (whole
application, `pico_serial_v1` + PICO2DAQ firmware, `ni_daqmx_v1`, ramp
storage, analysis, tooling; the PIC firmware and `pic_serial_v1` were not
reviewed). Items marked *Reproduced* were re-created with the headless test
harness (`AppController` offscreen) or by script, and the measured numbers
are quoted; items marked *by reading* were established from the code only.
No code was changed for this review. PyQt6 6.11 (the installed version)
aborts the process when an exception escapes a Qt slot (verified, exit code
134) and the app installs no exception hook — several entries depend on it.

Review basis: commit `1bb5a17` **plus the uncommitted working-tree changes
present on 2026-11-28** in `views/running_window.py`,
`views/live_ramp_window.py`, `models/data_model.py` and `tests/` (not part
of this review); line numbers refer to that tree (test suite there: 614
passed, 1 skipped). Coverage: read end to end — `app.py`, models, `core/`,
controllers, `services/hardware_service`, `data_exporter`, `shift_service`,
`ramp_storage`, `analysis_service`, the three catalog/pipeline modules,
`hardware/config`, `hardware/core`, the Pico and NI drivers, the Pico
firmware and PIO programs, the wizard and running-window views, the udev
and build tooling. Read in their computational part only (calculation,
parsing and error-handling paths, not the widget layout):
`services/live_ramp.py`, `services/ramp_analysis.py`,
`views/fft_analysis_dialog.py`, `views/analysis_widget.py`,
`views/hardware_config_editor.py`. Only outlined (standalone display
tools): `views/live_ramp_window.py`, `views/ramp_analysis_window.py`,
`views/oscilloscope_window.py`.

Severity scale:

- **HIGH** — data loss, silently wrong results, or a core flow (connect/save)
  that does not fail when it should.
- **MEDIUM** — a feature is wrong or missing in realistic configurations
  (split hardware, reload of archives, different ADCs), without direct data loss.
- **LOW** — cosmetic, dead code, fragile coupling, or metadata inconsistency.

---

## HIGH

### B43 — UPDATE FILE after loading a legacy CSV overwrites the original file with a ZIP *(reported 2026-11-28)*
- **Intended:** legacy CSVs are "loaded for offline analysis only"
  (README §4.3); saving writes a ZIP archive to a path the user chose in the
  save dialog or to the archive this application itself wrote. A source file
  must never be replaced without an explicit overwrite confirmation.
- **Current:** `handle_load_data` stores the loaded path in
  `session.file_path` (`controllers/measurement_controller.py:421`) and
  `update_after_load` turns the button into *UPDATE FILE*
  (`views/running_window.py:2400-2401`). `save_data` reuses
  `session.file_path` for *UPDATE FILE* (`views/running_window.py:2226-2243`)
  and `DataExporter.export_to_zip` opens that path with mode `'w'`
  (`services/data_exporter.py:134`) — no confirmation, no extension check.
  After loading `measurement.csv`, pressing *UPDATE FILE* replaces the CSV
  with ZIP binary content, shows "Measurement saved successfully." and the
  file can no longer be loaded (`load_file` only treats `.zip` names as
  archives; the CSV reader fails with a `UnicodeDecodeError`). The original
  header line (timing parameters, starting time) is not preserved anywhere:
  the ZIP's `data.csv` is rebuilt from memory with regenerated timestamps.
- *Reproduced:* 3-row legacy CSV → after `handle_load_data` +
  `handle_save_data(session.file_path)`: `zipfile.is_zipfile(path) == True`,
  original bytes replaced, only popup = success; reload fails.
- **Fix direction:** remember the path of the archive this app wrote (set
  only by a successful export) and use only that for *UPDATE FILE*; for a
  loaded CSV force the save dialog with a `.zip` name.

### B44 — Re-saving a loaded archive rebuilds its frozen hardware provenance from the current session *(reported 2026-11-28)*
- **Intended:** `hardware_settings` is **frozen** — "a snapshot of what the
  hardware actually did … not touched by the offline analysis"
  (HARDWARE_CONFIG §6.2); "Loading an archive always interprets it with its
  embedded configuration, so edits made to the workspace configuration after
  the run cannot corrupt the interpretation of old data" (§6.1). Editing the
  ROIs/results of a loaded archive and pressing *UPDATE FILE* is the way the
  offline analysis is persisted.
- **Current:** `handle_load_data` restores only the per-channel
  mask/capacitance, the ADC bits and the input range into the session; it
  keeps no copy of the archive's `hardware_settings` nor of the embedded
  `hardware_config.json` / `setup.json`. `handle_save_data` then calls
  `DataExporter.build_settings_dict(..., hardware_manager)`, which rebuilds
  `hardware_settings` from the **currently loaded** configuration
  (`services/data_exporter.py:41-50`: ADC bits and *last applied* range,
  `config_sha256`, `devices_summary()`) and embeds the **current**
  workspace's config and setup texts
  (`controllers/measurement_controller.py:226-229`):
  - with another configuration loaded, the archive's ADC block, config hash,
    hardware summary and both embedded files are replaced by those of the
    current bench — even right after the load-time warning "recorded with a
    different hardware configuration";
  - with no configuration loaded (offline PC — HARDWARE_CONFIG §5 step 5
    "Offline analysis: works without any workspace or hardware"), `adc`,
    `hardware_config_sha256` and `hardware` disappear and the embedded
    `hardware_config.json` and `setup.json` are dropped from the ZIP;
  - on the next load the ADC bits fall back to 12, the applied input range
    is lost (the running window keeps whatever range it had, see B61), the
    charge (`_pc`) variables of the trend plot vanish and the provenance
    checks compare against the wrong file.
  On the same path `timestamp_end` is recomputed as `start + N/f`
  (`:169-175`) instead of the archived value.
- *Reproduced:* archive measured with config A; with config B loaded:
  `hardware_config_sha256` A → B, embedded `hardware_config.json` == B,
  embedded `setup.json` == workspace B's. With no config loaded:
  `hardware_settings` reduced to `{channels, single_channel_mode}`, ZIP
  members `['data.csv', 'settings.json']`.
- **Fix direction:** keep the loaded archive's `hardware_settings` and
  embedded texts in the controller and write them back unchanged (only
  `analysis` and edited metadata change), or revive the atomic
  `update_analysis_in_zip` path that rewrites `settings.json` only (B17).

### B45 — A failed provenance write at measurement start silently saves an archive with an empty `data.csv` *(reported 2026-11-28)*
- **Intended:** the run's data is streamed to `.active_run.csv.tmp` and
  packaged at save (README §3 step 5, §4.2); if the temp files cannot be set
  up the measurement must fall back to memory for **both** the online path
  and the save, or the start must be refused.
- **Current:** `start_device` opens `.active_run.csv.tmp` first
  (`controllers/measurement_controller.py:650`) and sets
  `_online_csv_path`; if a later write in the same `try` fails with
  `PermissionError`/`OSError` — the settings snapshot (`:660-668`) or the two
  provenance copies (`:670-682`), e.g. a temp file held by a sync client or
  antivirus on Windows — the handler (`:684-691`) only shows a message and
  sets `session.file_path = None`, leaving `_current_file` and
  `_online_csv_path` set. `_update_loop` then stops writing rows
  (`session.file_path is None`, `:1008`), but `handle_save_data` still
  prefers "this run's online temp CSV" (`:134-141`) — a header-only file.
  The ZIP is written with an empty `data.csv`, "Measurement saved
  successfully." is shown and the temp files are then deleted
  (`:239-252`): nothing of the run survives.
- *Reproduced:* `.active_run.hardware_config.json.tmp` unwritable at start →
  277 rows in memory, online temp CSV = 1 line, saved `data.csv` = 1 line,
  success popup.
- **Fix direction:** in both `except` branches close the file and clear
  `_current_file`/`_online_csv_path` (as the write-error path of
  `_update_loop` does, `:1016-1024`), or refuse the start.

### B79 — NI reader: every channel but the first was unwritten buffer memory (flat CH1) — **FIXED** *(reported 2026-12-03)*
- **Intended:** each channel's samples reach the ramp sink under their own
  index — N = T_int/dt + 1 per channel, per window (README §2.1, §4.4).
- **Current (as found):** `_read_loop` allocated `np.empty((chans, block))`,
  read `n = min(avail, block)` samples per channel into it with
  `verify_array_shape = False` (the B30 fix) and delivered `buffer[:, :n]`.
  The wrapper hands DAQmx the array's raw pointer with `arraySizeInSamples
  = read_array.size` and `FillMode.GROUP_BY_CHANNEL`
  (`nidaqmx/_library_interpreter.py: read_analog_f64`), so the card packs a
  read from the **first element** of whatever it is given: channel 0's k
  samples, then channel 1's k, k being the count actually read — it knows
  nothing of a 2-D row stride (the wrapper's own docstring warns that an
  oversized array is not "separated into rows and columns properly"). Rows
  and channels coincided only when k == block. Every shorter read (the
  normal case at 1 MS/s: a USB delivery is a few hundred samples of a
  20 000 block) put channel 1 inside row 0's tail and never wrote row 1,
  which kept whatever `np.empty` or an older read had left — fresh pages
  are zeros → mid-scale → a flat line; k between block/2 and block left the
  tail of channel 1 followed by stale samples in row 1; a partial timeout
  packed the partial count the same way.
- *Reproduced* with the card's memory layout written by the test fake: the
  `examples/test_final` plan (ch2/AI1 listed first, ch1/AI6 second) streams
  CH2's ramp and delivers CH1 as 0.000 V on every sample; at dt = 1 ms
  (block = 20) the reads split 20/19/1 and CH1 becomes a mix of real,
  shifted and stale chunks. Swapping the two `adc_input` values keeps the
  channel order, so the flat line stayed on CH1. The fake's idealized
  `data[:, :want]` write is why the 39 driver tests were green; with the
  real layout two of them fail against the old driver
  (`test_reader_streams_converted_counts_with_indices`, B31). *Established*
  by reading the installed `nidaqmx` 1.6.0 source and emulating its memory
  behaviour — the bench symptom (flat CH1, correct CH2, independent of the
  terminals) is exactly its signature; not re-tested on the card.
- **Reachability:** every two-channel run since the B30 fix whose block is
  wider than one sample (`_block_size(1/dt) > 1`: roughly dt ≤ 10 ms in
  ramp mode, T_int ≤ 10 ms in markers mode). CH1 of the ramp `.bin` files
  and the CH1 start/stop pairs in `data.csv` — hence every CH1 statistic —
  hold unwritten memory for most of such a run; single-channel plans are
  unaffected (one row). Archives recorded in two-channel ramp/markers mode
  under those conditions before this date should be treated as
  CH1-corrupt.
- **Fixed (2026-12-03):** the reader reads into an exactly shaped,
  contiguous `(chans, n)` view of a flat store and takes the delivery view
  by the count actually read. The fake now writes memory the way the card
  does (and never transfers more per channel than requested). Regression
  tests: `tests/test_ni_driver.py`
  (`test_short_reads_keep_the_channels_apart`,
  `test_ch1_streams_when_ch2_is_listed_first_in_the_config`,
  `test_mixed_read_sizes_at_low_rate_keep_the_channels_apart`).

---

## MEDIUM

### B21 — Config-less simulation ignores the integration/reset times typed in the wizard *(reported 2026-09-27)*
- **Intended:** the values the user types in Step 2 (integration time, reset
  time) drive the simulated measurement and are recorded in the archive's
  `timing_settings` — the wizard's *Apply Configuration* reports success, so
  the user must be able to trust the reported timing.
- **Current:** without a loaded hardware configuration (e.g. `python app.py
  -s` with no workspace) the timing preview never runs:
  `SetupController.on_timing_calculation_requested` returns early when no
  timing controller is assigned (`controllers/setup_controller.py:164-167`),
  so `session.int_time` / `reset_time` / `sample_freq` are never updated from
  the inputs. The simulate path of *Apply Configuration* also returns success
  without applying anything (`controllers/setup_controller.py:148-151`).
  The measurement then runs with the session defaults (1 s / 1 s, 1 Hz)
  regardless of the typed values, and the archive records those defaults.
- Verified live: typing 100 µs / 50 µs and applying in config-less simulation
  leaves the session at 1 s / 1 s.
- Related: such a run also records the `SessionModel` 100 pF capacitance
  placeholder (`models/session_model.py:57-58`) in
  `hardware_settings.channels` of the archive (`services/data_exporter.py:54-63`),
  since the gain-table values that normally overwrite it are never applied.
- **Fix direction:** update the session timing in the preview/apply paths even
  when no timing controller exists (quantization = identity in simulation), and
  never export the capacitance placeholder when no config was applied.

### B22 — Mid-run acquisition errors are never surfaced; `HardwareService.has_error()` is dead code *(reported 2026-09-27)*
- **Intended:** when the acquisition fails during a run (transport error,
  reader-thread crash), the measurement loop notices, alerts the user and
  stops the run cleanly.
- **Current:** the drivers set their *own* `_error` flag when their reader
  thread dies (`hardware/pico/pico_daq.py:751`, `hardware/pic/pic_daq.py:425`,
  `hardware/ni/ni_daqmx.py:331`), but `HardwareService` never reads it — its
  `_error` is only set in `start_receiving` *before* the stream starts
  (`services/hardware_service.py:29-56`). The error branch in
  `MeasurementController._update_loop`
  (`controllers/measurement_controller.py:851-857`), which is supposed to
  surface the failure, can therefore never fire during a run. A mid-run
  failure leaves the dashboard silently frozen at the last sample with the
  button still showing STOP; the user only finds out at stop time
  ("Stop command failed") or by noticing no new data. The NI driver at least
  reports `_error` at `stop_measurement` (its stop returns failure).
- **Fix direction:** propagate the acquisition driver's error flag into
  `HardwareService` (e.g. `has_error()` consults the active acquisition
  driver), so the existing `_update_loop` error branch becomes reachable; on
  that path also finalize the ramp sink and close the temp CSV.

### B23 — Running window's charge scaling uses a hardcoded 5 V default instead of the applied ADC input range — **FIXED** *(reported 2026-09-27, fixed 2026-10-28)*
- **Intended:** the ADC context is dynamic end-to-end (B6): the charge
  conversion `Q = C · ΔV` uses the input range actually applied during the
  run (known from `HardwareManager.get_adc_settings()` at Apply
  Configuration, and from `hardware_settings.adc.input_range_volts` when an
  archive is loaded).
- **As found:** every charge conversion in the running window uses
  `setting_tab.adc_range` — a class attribute defaulting to 5
  (`views/running_window.py:2766`) bound to the editable "ADC Range [V]"
  spinboxes, which default to 0–5 V (`views/running_window.py:2822-2830`) and
  are never initialized from the hardware config nor from a loaded archive.
  Consequences: with the Pico (fixed 0–3.3 V) the live statistics table's pC
  columns (`fill_result_table`, `views/running_window.py:1788-1824`), the
  charge histogram axis and the channel-ROI region bounds
  (`views/running_window.py:1262-1264`, `1601-1631`) are wrong by 3.3/5; with
  the NI (default ±5 V, counts zero-based at −5 V) the span is wrong by 2×
  and the mean charge carries a C·5 pC offset. The user can type the correct
  values by hand, but nothing tells them the defaults are wrong.
- **Fixed:** `SessionModel.adc_input_range` (+ `adc_input_range_changed`)
  carries the applied range — set by the setup controller after
  `set_input_range` (`get_adc_settings()`) and by the measurement controller
  from a loaded archive's `hardware_settings.adc.input_range_volts` — and
  the running window's scaling context (`adc_range` span + `adc_min_volts`)
  follows it; the old editable "ADC Range [V]" spinboxes were removed
  (their 0-5 V values remain the fallback for simulation/legacy files,
  where no range is known). The per-count factor also became the exact
  inverse of the drivers' conversion (`span / (2^bits − 1)` — one count
  below the histogram bin count, matching the NI driver and the offline
  `counts_to_pc_factor`), and Voltage mode adds the range minimum to the
  absolute start/stop curves. Regression tests:
  `tests/test_running_window_scaling.py`.

### B24 — NI stream not aligned to the integration-window grid (start ordering) — **FIXED** *(reported 2026-09-27)*
- **Intended:** the first converted sample of a ramp/markers stream is the
  first CONV_START edge after the timing start — sample 0 of window 0, the
  alignment the window extractor (`services/ramp_storage.py`) and the
  `IRampSink` contract assume.
- **Current (as found):** `HardwareService.start_receiving` started the
  *timing* engine first ('S' to the Pico — edges flow within µs) and only
  then the NI task, whose `task.start()` ran inside the reader thread tens
  of ms later. The USB-6451 ignores AI Sample Clock while no acquisition is
  in progress, so the first converted sample landed at an arbitrary phase
  inside a window: markers mode paired (stop_k, start_{k+1}) — negative
  differences, every row NaN (~50% of runs, the phase is random); ramp mode
  chunked with a permanent phase offset (pairs spanned the reset gap, the
  .bin time grid shifted). Nothing detected or re-synchronized, and the unit
  tests hid it (fake reader and simulator emit window-aligned whole blocks
  starting at index 0).
- **Fixed (2026-09-27):** arm the clock consumer before the clock producer.
  `NIDAQmxAcquisition.start_measurement` now starts the task *before*
  returning (verified: the regression test checks the task is armed at the
  moment the timing 'S' is sent, and fails on the old ordering);
  `start_receiving` arms the acquisition first and starts the timing second,
  stopping the armed acquisition again if the timing start fails; the NI
  reader treats DAQmx read timeouts (-200284) as "no CONV_START edges yet —
  keep waiting" (the armed task legitimately sees no samples until 'S').
  The firmware guarantees alignment: no edges during reset/settle, first
  integration edge at t=0 of the window (raspberry_copy/README.md), so the
  first edge after 'S' defines window 0. All-in-one Pico runs are unaffected
  (firmware-synchronized ADC). Regression tests:
  `tests/test_ni_driver.py` (`test_acquisition_is_armed_before_timing_start`
  and the arming/timeout-tolerance/cleanup tests).

### B25 — Single-channel ramp/markers crashes the measurement loop — **FIXED** *(reported 2026-09-27)*
- **Intended:** the classic pipeline has a fixed two-channel data shape; a
  single-detector run emits the absent CH2 sentinel-filled (NaN after
  conversion), exactly like the µC drivers do — regardless of which
  acquisition hardware produces the stream.
- **Current (as found):** `RampWindowExtractor._drain` built the emitted
  tuple over the *configured* channels only, so a one-detector split-hardware
  run (ch2 omitted, HARDWARE_CONFIG §2.3) emitted 1-tuples
  `((start, stop),)`. `convert_data_debug` unpacks the two-channel shape
  unconditionally and raised `ValueError` — inside `ingest_raw_batch`, called
  from the 50 ms Qt timer slot, where an unhandled exception aborts the
  PyQt6 process. Single-channel *simulation* of ramp mode crashed the same
  way (same sink). The end-to-end tests all used two channels, so the suite
  never exercised the shape.
- **Fixed (2026-09-27):** the extractor gained an optional `pad_sentinel`;
  with it, every emitted pair carries both channel slots and an absent
  channel is filled with `overflow_sentinel(bits)` — the same convention as
  the drivers, NaN-mapped downstream. `RampStorageService` derives the
  sentinel from its channel metadata automatically;
  `RampPairExtractorService` (markers mode) takes `adc_bits`, passed by the
  controller from the session. Two-channel runs emit byte-identical pairs.
  Regression tests: `tests/test_ramp_storage.py`
  (`test_single_channel_pairs_are_sentinel_padded_like_the_drivers` —
  through `convert_data_debug` *and* a full `DataModel.ingest_raw_batch`,
  the reported crash path — plus the markers-sink and two-channel checks).

### B26 — PFI0 clock input out of spec: digital logic family left at the 5 V default — **FIXED** *(reported 2026-09-27)*
- **Intended:** the Pico's 3.3 V CONV_START drives the NI's sample-clock
  input within the guaranteed logic levels.
- **Current (as found):** the USB-6451's shared digital logic family
  defaults to **5 V**, whose guaranteed V_IH is **3.66 V** (specs Table 17) —
  below the Pico's 3.3 V high (the 3.3 V family needs only 2.00 V). The
  driver documented "digital, 3.3 V" but never configured the family: the
  clock was out of spec and would only work marginally (real thresholds sit
  below the worst-case guarantee).
- **Fixed (2026-09-27):** `connect()` sets `dig_port_logic_family` to 3.3 V
  on the clock's physical channel (nidaqmx `LogicFamily.THREE_POINT_THREE_V`,
  shared for all digital lines per the manual) and fails the connection when
  the set is rejected — an out-of-spec clock is never armed. Regression
  tests: `tests/test_ni_driver.py`
  (`test_connect_sets_33v_logic_family_on_pfi0`,
  `test_connect_fails_when_logic_family_cannot_be_set`).

### B27 — Low-rate markers stream: ~100 s delivery lumps and the buffered tail lost at stop — **FIXED** *(reported 2026-09-27)*
- **Intended:** the live pipeline tracks the measurement rate, and every
  acquired sample reaches the sink — in markers mode the samples ARE
  measurement rows.
- **Current (as found):** the read block size was floored at 1024 samples
  and the read timeout scaled as 10 block times: at markers rate = 1/T_int,
  T_int = 100 ms meant one read per **~102 s** (dashboard frozen in between)
  and a ~17 min timeout; at STOP, `task.stop()` discarded whatever sat
  unread in the DAQmx buffer — up to 1023 windows of analysis data, silently.
- **Fixed (2026-09-27):** the block size targets ~20 ms of samples with **no
  floor** (1 sample per read at 10 S/s); the read timeout is bounded to
  [0.5, 2] s; `stop_measurement` joins the reader FIRST — it drains the
  buffer with `READ_ALL_AVAILABLE` before `task.stop()` discards it. The
  drain also exposed (and the test pinned) a second bug: a stop landing
  mid-wait used to re-raise the read timeout and skip the drain entirely.
  Regression tests: `tests/test_ni_driver.py`
  (`test_block_size_and_read_timeout_scale_with_rate`,
  `test_stop_drains_the_buffered_tail_before_task_stop` — with a fake that
  discards its buffer on task stop, so only drain-before-stop passes).

### B28 — Markers mode inherits the firmware's ramp-dt cap; the preview hid it — **FIXED** *(reported 2026-09-27)*
- **Intended:** window markers (split hardware, ramp sampling off, dt =
  T_int) work for the full validated integration-time range — the software
  generator has no dt-coupled bound — and a configuration the hardware
  cannot realize is rejected with a specific reason, not a generic failure.
- **Current (as found):** the firmware's `P` command validation applied the
  PIO 16.8-divider bound (≈ 4369 µs) to **both** generators, so markers mode
  only worked for T_int ≤ ~4.37 ms; the driver mirrored that cap faithfully.
  The UI preview swallowed the mirror's rejection and fell back to the
  no-ramp numbers: the user saw plausible true values, then a generic
  "Failed to apply configuration".
- **Fixed (2026-09-27):** the firmware lifted the `P` cap for the software
  generator and was bumped to **PICO2DAQ 2.1, now the required version**
  (2.0 support removed from the driver — no version gate, no fallback
  bound). The driver's ramp-dt limit is the general time range (10 s),
  enforced in `calculate_ramp_timing` and `configure_ramp`;
  `HardwareManager.preview_timing` re-raises the mirror's rejection instead
  of falling back; the timing window shows the specific reason
  (`on_configuration_result(False, message)`).
  Regression tests: `tests/test_pico_driver.py`
  (`test_long_integration_markers_mirror`,
  `test_dt_beyond_the_time_range_rejected`), `tests/test_timing_routing.py`
  (`test_preview_rejection_is_raised_not_swallowed`).

### B30 — The B27 stop-drain was ineffective against the real nidaqmx wrapper — **FIXED** *(reported 2026-09-27)*
- **Intended:** `stop_measurement`'s drain empties the DAQmx buffer into
  the sink before `task.stop()` discards it (B27).
- **Current (as found):** the drain called
  `read_many_sample(buffer, READ_ALL_AVAILABLE, timeout=0.1)` with the
  fixed (chans, block) buffer. On the real wrapper, READ_ALL resolves —
  via `_calculate_num_samps_per_chan` — to `in_stream.avail_samp_per_chan`,
  and `_verify_array` (shape verification ON by default) then demands
  `buffer.shape == (chans, avail)` EXACTLY: any avail != block raises
  `DaqError`, which the drain's `except Exception: break` swallowed —
  nothing was drained, `task.stop()` discarded the tail. The fake
  implemented min(avail, buffer) semantics and skipped verification, so
  its test could not catch this.
- **Fixed (2026-09-27):** the reader is created with
  `verify_array_shape = False` and reads explicit counts
  `n = min(in_stream.avail_samp_per_chan, block)` in a loop (main loop
  and drain) — READ_ALL_AVAILABLE is never requested into a fixed buffer.
  The fake reader now mirrors the real wrapper's contract (READ_ALL
  resolution, exact-shape verification, partial-transfer semantics), so
  the old pattern fails the tests. Regression tests: `tests/test_ni_driver.py`
  (`test_never_reads_all_available_and_disables_shape_verification`,
  `test_stop_drains_the_buffered_tail_before_task_stop`).

### B31 — A partial read timeout silently shifted the window grid — **FIXED** *(reported 2026-09-27)*
- **Intended:** every sample DAQmx transfers reaches the sink with a
  contiguous index — a lost batch must be recorded as a gap, never
  absorbed silently.
- **Current (as found):** on a read timeout with partial data (transport
  hiccup mid-run), DAQmx has already removed the transferred samples from
  its buffer and written them into the caller's array, raising
  `DaqReadError` with the count. The driver matched only the error code
  and `continue`d: the partial samples were discarded, the counters did
  not advance, and the next block was delivered under the old contiguous
  index — no gap recorded, every subsequent window misaligned (the B24
  failure mode reintroduced). The pre-'S' wait was benign (partial = 0).
- **Fixed (2026-09-27):** timeouts are handled in one place
  (`read_count`): a partial count is delivered from the buffer and the
  counters advance before the wait continues. With B30's avail-based
  reads, mid-run partial timeouts are structurally impossible (the
  requested samples are already in the buffer when the read is issued);
  the delivery path is the defensive net. Regression test:
  `tests/test_ni_driver.py`
  (`test_partial_timeout_delivers_transferred_samples`).

### B32 — Stop order undercut the drain (stale comment after B24) — **FIXED** *(reported 2026-09-27)*
- **Intended:** stop mirrors the B24 start order: timing engine first
  ('E' — the Pico finishes its current cycle, the edge train ends), then
  the acquisition (drain a static buffer, then task.stop()).
- **Current (as found):** `HardwareService.stop_receiving` still stopped
  the acquisition before the timing — its "Symmetric to the start"
  comment was stale after B24 inverted the start. During the drain the
  Pico kept producing edges: the drain never emptied, the 6 s join
  expired, `task.stop()` killed the reader and discarded the residual
  buffer — and with B30 fixed, every stop would have taken ~6 s.
- **Fixed (2026-09-27):** `stop_timing_signal()` runs first, then
  `acquisition.stop_measurement()`. Regression test: `tests/test_ni_driver.py`
  (`test_stop_stops_timing_before_the_acquisition`).

### B33 — The timing window's rejection reason was written to a hidden label — **FIXED** *(reported 2026-09-27)*
- **Intended:** the B28 preview-rejection reason is visible while the
  user edits, and apply-time rejections show it too.
- **Current (as found):** `on_configuration_result(False, msg)` wrote the
  reason into the status frame, which stays invisible until the first
  Apply press (`setVisible(True)` only in `on_send_press`) — during
  editing the reason went to a hidden label; and the Apply-time failure
  passed no message, showing the generic text.
- **Fixed (2026-09-27):** the failure branch of `on_configuration_result`
  makes the frame visible; `HardwareManager.configure_timing` validates
  through the driver's mirror BEFORE touching hardware and raises
  `ValueError` with the reason, which `SetupController` threads into
  `on_configuration_result(False, reason)`. Regression tests:
  `tests/test_ni_driver.py`
  (`test_configure_timing_raises_the_mirror_reason`,
  `test_time_window_failure_branch_makes_the_status_frame_visible`).

### B34 — Simulation Apply reported success for configurations the preview had rejected — **FIXED** *(reported 2026-09-27)*
- **Intended:** Apply must never report success for a configuration the
  timing mirror cannot realize — in simulation there is no hardware to
  refuse it later, so the validation has to happen at Apply time.
- **Current (as found):** the simulate path of *Apply Configuration*
  returned success unconditionally
  (`controllers/setup_controller.py`, before the fix), so a configuration
  the preview had just rejected (e.g. markers mode with an out-of-range
  dt) showed "Applied Successfully". (The preview-rejection display itself
  was already fixed with the B33 frame visibility; the reviewer's report
  predates that commit.)
- **Fixed (2026-09-27):** `HardwareManager.validate_timing()` runs the
  driver's mirror as a pure check (shared by `configure_timing`), and the
  simulate path of Apply calls it first — a rejection shows the specific
  reason instead of success. Without a timing controller (config-less
  simulation) nothing is validated yet — see B21 for that remaining gap.
  Regression test: `tests/test_ni_driver.py`
  (`test_configure_timing_raises_the_mirror_reason` covers the shared
  helper).

### B35 — Ramp preview ≠ applied timing: Apply re-quantized the mirror's output — **FIXED** *(reported 2026-09-28)*
- **Intended:** the wizard's true-values card, the session and the archive
  describe the timing the hardware actually runs; Apply programs exactly
  what the preview showed (README §2.1, "the true-values preview, the
  applied configuration and the firmware's Q all report the same numbers").
- **Current (as found):** the wizard's Apply sent the *preview-quantized*
  session values (`int_time_us = session.int_time * 1e6`) back into
  `configure_ramp`, which runs the exact mirror a **second** time. For
  non-grid dt on the PIO generator (dt ≤ 100 µs not on the 1/3840 µs
  divider grid) the double floor loses one integration interval: dt =
  7.31 µs with T_int = 100.0066 µs previewed 95.03 µs / 14 pulses but
  programmed 87.72 µs / 13 pulses — with the one-time `Q` verification
  comparing against the second (self-consistent) mirror pass, so nothing
  detected it. Grid dt and the software generator were immune, hiding the
  bug from every "nice" test value.
- **Fixed (2026-09-28):** the wizard collects the TYPED values once
  (`TimeWindow._collect_timing_values`, shared by preview and Apply), so
  the mirror sees identical inputs in both passes; after a successful
  Apply the session is refreshed from the same mirror. The PIO raw-count
  math (`div/div_frac8/reset_pio/intervals`) now lives in one helper
  (`_pio_raw_counts`) shared by the mirror and the `O` command, so the
  programmed counts cannot drift from the preview. Regression tests:
  `tests/test_ramp_alignment.py`
  (`test_apply_sends_the_typed_values_not_the_previewed_session`),
  `tests/test_pico_driver.py`
  (`test_configure_ramp_o_counts_match_the_mirror`).

### B36 — Ramp window extractor derived its window size lossily — silent grid misalignment — **FIXED** *(reported 2026-09-28)*
- **Intended:** the sink chunks the stream on exactly the number of
  CONV_START edges the generator emits per window (a hardware guarantee);
  a mismatched window size silently pairs (stop_k, start_k+1) with no gap
  recorded — the contiguity check sees nothing.
- **Current (as found):** `MeasurementController._start_ramp_storage`
  re-derived `N = round(session.int_time / session.ramp_dt_s) + 1` from
  the quantized integration time and the **requested** dt, while the
  firmware emits `floor(int/(150·dt)) + 1` edges. With dt truncated
  (dt_eff < dt) the division drifts by `intervals·(dt−dt_eff)/dt`: at
  dt = 7.31 µs with T_int = 10 s the extractor expected 1 367 972
  samples per window against 1 367 990 hardware pulses — 18 samples of
  accumulating phase error per window. Combined with B35 even short runs
  mismatched (N 14 vs 13 pulses). The simulator and the NI reader's
  expected rate re-derived the same quantity, and the unit tests passed
  `samples_per_window` explicitly — the pattern that hid B24.
- **Fixed (2026-09-28):** `ActualTiming` now carries the applied window
  geometry (`samples_per_window`, `ramp_dt_eff_us`) from the driver's
  mirror — the single source of truth. The session stores it at
  preview/Apply; the ramp sink, the simulator and the AQR1 headers
  consume it verbatim; no consumer re-derives int/dt any more.
  Regression tests: `tests/test_ramp_alignment.py`
  (`test_preview_threads_the_applied_geometry_into_the_session`,
  `test_long_integration_drift_case_matches_the_hardware_pulse_count`,
  `test_markers_preview_sets_two_samples_per_window`,
  `test_markers_sink_chunks_on_the_session_geometry`), plus the scripted
  end-to-end chain check `temp/verify_ramp_chain.py`.

### B37 — The applied ADC input range was never recorded; archives and ramp headers carried the declared default — **FIXED** *(reported 2026-09-28)*
- **Intended:** `hardware_settings.adc.input_range_volts` and the AQR1
  header record the range **applied** during the run (HARDWARE_CONFIG
  §6.2), and the charge conversion uses it.
- **Current (as found):** `set_input_range` forwarded the wizard's choice
  to the driver and the knowledge died there — `get_adc_settings()`
  always returned the config's declared default. A NI run at ±0.2 V
  recorded (and offline-converted with) ±5 V: charges wrong by 25×,
  silently. (Distinct from B23, the running window's hardcoded 5 V.)
- **Fixed (2026-09-28):** the manager remembers the last successfully
  applied range and reports it through `get_adc_settings()` (archives,
  ramp headers, the charge factor). Regression test:
  `tests/test_hardware_manager.py`
  (`test_applied_input_range_is_reported_until_reapplied`).

### B38 — Crash recovery relabeled every ramp file "internal" — **FIXED** *(reported 2026-09-28)*
- **Intended:** `recover_ramp_file` trims a crashed temp file to its last
  whole window and rewrites the header with the same facts it was
  recorded with.
- **Current (as found):** `parse_header` returns the timing mode as the
  numeric code, `RampFileMeta` expects the name and `header_bytes` maps
  unknown names to 0 — every recovered `.bin` came back `internal`
  regardless of the run's mode.
- **Fixed (2026-09-28):** the code→name inverse map (`MODE_NAMES`).
  Regression test: `tests/test_ramp_storage.py`
  (`test_recover_preserves_the_timing_mode`).

### B39 — A dead ramp writer thread hung `close()` forever — **FIXED** *(reported 2026-09-28)*
- **Intended:** `close()` bounds every wait; a failed writer surfaces its
  error and still finalizes the files.
- **Current (as found):** `close()` queued its stop sentinel with an
  unbounded `put` — with the writer thread dead (its catch-all handler
  exits without draining) and the bounded queue full, `put` blocked
  forever *before* the 30 s join timeout could even start: the UI thread
  hung on STOP. The markers-mode pair extractor had the same pattern.
- **Fixed (2026-09-28):** the sentinel put is bounded (5 s); on expiry the
  failure is recorded in the summary/index and the files are finalized
  anyway. Regression test: `tests/test_ramp_storage.py`
  (`test_close_returns_when_the_writer_thread_died`).

### B40 — Ramp routing/robustness gaps around the ramp path — **FIXED** *(reported 2026-09-28)*
- Four smaller findings fixed together:
  - **Ramp on ramp-incapable timing fell through generically**:
    `timing_mode_for(True)` returned "ramp" before consulting
    `supports_ramp_sampling`; the PIC's `configure_ramp` then failed with
    a generic message. It now raises `ValueError` with the reason,
    surfaced by the preview and Apply (test_timing_routing.py).
  - **Markers mode with a non-grid T_int ≤ 100 µs was rejected with a
    misleading message**: the PIO mirror raised "int must be at least one
    dt interval" when the real cause was cycle-flooring (dt = int) or a
    sub-tick reset. The mirror now clamps exactly like the firmware
    (`recompute_ramp_params`): interval flooring → one interval, sub-tick
    reset → one dt/10 tick; only a genuine int < dt is rejected, with a
    message naming the constraint (test_pico_driver.py).
  - **The one-time `Q` verification ignored the `pulses` field** — the
    one field that would have caught B35/B36. It is now verified exactly
    on the PIO path, where `O` programs it verbatim
    (`test_configure_ramp_verifies_pulses_via_q`). (The software path
    skips it: the 2.1 firmware derives the pre-run `Q` display pulses
    from the un-floored dt while the engine — and the mirror — floor dt
    to cycles first; the engine overwrites the display at run start.)
  - **A failed measurement start left the temp CSV open**, and the DAQmx
    host buffer was never sized explicitly (an undersized buffer turns a
    transient host stall into a fatal overrun). Fixed in
    `MeasurementController.start_device` / `NIDAQmxAcquisition`
    (`input_buf_size` ≈ 5 s of stream, bounded; test_ni_driver.py).

### B41 — UPDATE FILE fed the saved ZIP back in as its own data source — **FIXED** *(reported 2026-09-28)*
- **Intended:** a re-save of a stopped measurement (the UPDATE FILE button
  after a first save, or SAVE AS) rewrites the archive from the measurement
  still held in memory; the raw data of a run must never depend on which
  files a previous save happened to leave behind.
- **Current (as found):** `handle_save_data` chose its raw-data source as
  `session.file_path` whenever `_current_file` existed — but STOP never
  cleared `_current_file`, and the first successful save repointed
  `session.file_path` at the **ZIP**. Every subsequent save therefore called
  `export_to_zip(temp_csv_path=<the ZIP>, zip_filepath=<the same ZIP>)`: the
  ZIP was truncated on open, then read back as `data.csv` (binary garbage),
  the export still reported success — and with the workspace
  `.active_run.csv.tmp` deleted by the first save's cleanup, the run's raw
  data was gone (HIGH by the scale above: silent data loss on the normal
  campaign flow run → save → update). Two adjacent defects on the same
  path: the re-saved `settings.json` dropped the `ramp` section (publishing
  runs only once), silently unlinking the archive from its ramp folder; and
  loading an archive after an earlier unsaved run left that run's temp CSV
  as the source for saving the *loaded* measurement.
- **Fixed (2026-09-29):** the run's online temp CSV is tracked explicitly
  (`_online_csv_path`: set at start, reset at start and on archive load)
  and used as the save source only while it exists and the online writer
  stayed healthy; otherwise the CSV is rebuilt from `DataModel` memory (the
  no-workspace path). `session.file_path` is never used as a data source.
  The published ramp section is remembered (`_ramp_meta`) and re-linked by
  later saves of the same run; the memory temp is cleaned up on the flag
  that created it, not on `_current_file`.
- Regression tests: `tests/test_save_update.py`
  (`test_update_after_save_keeps_data_csv` — byte-equal `data.csv` across
  the first save and UPDATE FILE, both failing on the pre-fix code with a
  garbage second `data.csv`; `test_resave_keeps_the_published_ramp_section`).

### B42 — The time chart's axis re-derived the sample period as int + reset — **FIXED** *(reported 2026-10-19)*
- **Intended:** the time window's x axis shows the same times as the
  archived `data.csv` timestamps (`index / sample_freq`), which use the
  **applied** period the timing driver's mirror reports — reset + settle +
  N·dt, including every driver/firmware dead time even when the reset time
  is tiny.
- **Current (as found):** `init_time_chart` set the bottom-axis scale to
  `int_time + reset_time` — exact only in `internal` timing.  In
  ramp/markers mode the real period differs (markers ≈ reset + 2·T_int;
  with the PIO generator's 2·dt settle up to ≈ 4·T_int), so the displayed
  times drifted linearly against the archived timestamps — with a small
  reset the plot looked like "multiples of the integration time" while the
  CSV was correct.  The mis-scaled axis also displaced the time-ROI
  regions' on-screen second readouts (they are placed by `seconds ×
  sample_freq`, i.e. the correct basis) and disagreed with the moving
  window's seconds→points conversion.
- **Fixed (2026-10-19):** new `SessionModel.sample_period_s` — 1 / the
  applied sample frequency (the data.csv basis), falling back to the
  applied period, then to int + reset for legacy sessions carrying
  neither — used as the axis scale.  Internal mode is numerically
  unchanged (its period IS int + reset).
- Regression tests: `tests/test_time_axis.py` (the property's chain incl.
  legacy fallbacks, and the axis scale through the real
  `RunningWindow.init_time_chart` for markers-mode and internal-mode
  timings; all fail on the pre-fix code).

### B46 — The estimators are computed on the UI thread with a bootstrap count proportional to the record length *(reported 2026-11-28)*
- **Intended:** "Heavy computation (statistics, bootstrap, FFT) is vectorised
  with numpy and, for the bootstrap, parallelised with a thread pool"
  (README §2.2); `AnalysisService` exists "to prevent blocking the UI"
  (ARCHITECTURE §5.5). *Update Results* must return promptly for the record
  sizes the app acquires.
- **Current:** `MeasurementController.calculate_results` runs
  `core.calc_stat.calculate_results` synchronously inside the button slot
  (`controllers/measurement_controller.py:1130-1135`). Every method draws
  `n_bootstraps = ⌈n/10⌉` resamples (`core/calc_stat.py:231, 659, 957`),
  each an O(n) gather, so the cost grows with n² — plus three
  `optimal_block_length` calls per channel (O(n^1.5) each). Measured on this
  machine, both channels:
  n = 10⁴ → 0.3 s; n = 10⁵ → 20.6 s; n = 3·10⁵ → 184 s.
  A 30 s run at 10 kS/s (3·10⁵ samples) freezes the window for three
  minutes; 10⁶ samples (100 s at 10 kS/s, 4 s at the Pico's 250 kS/s) is
  out of reach. The window is "not responding" for that time; the same
  `⌈n/10⌉` is what `n_bootstraps` in the archive reports (B64). The FFT
  analysis dialog runs the same bootstrap for its Mean/Variance
  uncertainties (`calculate_fft_block`, `calc_bootstrap=True`) on the UI
  thread, with the same cost.
- *Reproduced:* `core.calc_stat.calculate_results` timed directly.
- **Fix direction:** a fixed resample budget (the bootstrap standard error
  only improves as 1/√B — nothing is gained beyond a few thousand), compute
  the optimal block length once per channel and share it between methods,
  and run the calculation in a worker thread, applying the result when it
  finishes.

### B47 — Moving average/variance uses a direct convolution with a one-second window on the UI thread, also when an archive is loaded *(reported 2026-11-28)*
- **Intended:** as B46; loading an archive shows its plots without freezing.
- **Current:** `AnalysisService.calculate_moving_average_variance` calls
  `np.convolve(..., mode="valid")` twice (`services/analysis_service.py:68-71`),
  an O(n·w) direct convolution, with `window_points = round(window_s ·
  f_s)` (`controllers/measurement_controller.py:1136-1138`; the spinbox
  defaults to 1 s, so w = f_s). Measured per channel: 1.4 s at n = 10⁶,
  w = 5·10³; 11.3 s at n = 10⁶, w = 10⁵. It runs for both channels inside
  `calculate_results`, which `update_after_load` invokes automatically
  (`views/running_window.py:2408`): loading a 100 s archive taken at
  100 kS/s freezes the window for about 4 minutes, and the cost grows with
  the square of the duration (n ∝ duration, w = f_s).
- *Reproduced:* timed directly; extrapolated from the measured n·w cost.
- Also here: the moving variance is the biased `E[x²] − E[x]²`, and NaNs are
  dropped before the convolution, so gaps are closed.
- **Fix direction:** cumulative sums (O(n), exact) or
  `scipy.signal.fftconvolve`/`oaconvolve`; off the UI thread; do not
  recompute the analysis plots at load unless asked.

### B48 — Multi-measurement analysis aborts on a constant axis expression *(reported 2026-11-28)*
- **Intended:** "Validation never raises for user input"
  (ARCHITECTURE §6.4); a formula problem is shown in the status line.
- **Current:** `run_pipeline` assumes vector results — `finite[i]`,
  `selected[i]`, `x_res.values[idx]` (`services/multi_analysis_service.py:140-147,
  160-191`). A formula without any variable (a reference line such as `2`,
  or numbers typed in both fields while editing) yields scalars →
  `IndexError`. The dialog catches only `FormulaError`
  (`views/multi_analysis_dialog.py:692-696`), and `replot` is connected
  directly to the 450 ms debounce timer and to several widgets → the
  exception escapes the slot and the process aborts — during a running
  measurement the Pico is left streaming (B51).
- *Reproduced:* `x='1', y='2'` → `IndexError: invalid index to scalar
  variable`; `x='index', y='2'` and `x='1', y='var_yd_ch1'` likewise.
- **Fix direction:** broadcast constant expressions to the record count
  (`np.broadcast_to`), or reject them in `validate`; wrap `run_pipeline` in
  `except Exception` in `replot`.

### B49 — The formula sandbox leaks exceptions that are not `FormulaError` *(reported 2026-11-28)*
- **Intended:** `evaluate_formula` "Raises FormulaError on invalid syntax,
  disallowed constructs or unknown variables"
  (`core/formula.py:100-107`); nothing else may escape for user input.
- **Current:** `validate`/`referenced_names` catch only `SyntaxError`
  (`core/formula.py:59, 79`) and `_eval_node` evaluates constants as Python
  floats outside the `np.errstate` guard (`:214-215, 253-258`);
  `_check_node`/`_eval_node` recurse once per operator. *Reproduced:*
  `10 ** 400` → `OverflowError`; `0 ** -1` → `ZeroDivisionError`;
  `(-2) ** 0.5` → `TypeError` (complex result); `"1 + " * 2000 + "1"` →
  `RecursionError` — the last one already in `validate`, which
  `_schedule_validation` calls on every keystroke
  (`views/multi_analysis_dialog.py:629-660`). Each of these escapes the Qt
  slot and aborts the process.
- **Fix direction:** evaluate with numpy scalars (or convert
  `ArithmeticError`/`ValueError`/`TypeError` into `FormulaError`), and bound
  the expression length and AST depth before parsing.

### B50 — Start, stop and save let transport and file-system exceptions escape their Qt slots *(reported 2026-11-28)*
- **Intended:** "errors are surfaced per-operation through
  `QMessageBox.critical` in the controllers/app handlers" (ARCHITECTURE §2);
  a dead board at START/STOP must yield "Start/Stop command failed", and a
  failing temp-file cleanup must never cost the user the save confirmation.
- **Current:** no exception hook is installed and PyQt6 6.11 aborts on an
  exception escaping a slot. Unguarded paths:
  - `HardwareService.start_receiving`/`stop_receiving` → the Pico driver's
    `start_measurement`, `stop_measurement`, `start_timing`, `stop_timing`
    and `_send_command` do raw `serial.write/read/reset_input_buffer`
    (`hardware/pico/pico_daq.py:339-361, 1007-1043, 1075-1146`);
    `MeasurementController.start_device` (`:717`) and
    `handle_stop_measurement` (`:951`) do not catch. *Reproduced* with a
    port that raises `SerialException` (the unplugged-board case): the
    exception escapes all four entry points.
  - `handle_save_data`'s temp cleanup `os.remove(tmp)`
    (`controllers/measurement_controller.py:239-252`). *Reproduced:* the
    `OSError` escapes right after the archive was written; "Measurement
    saved successfully." is never shown (a `PermissionError` on a temp file
    still held by another process is the realistic case on Windows).
  - `AppController._on_hardware_edit` reads the linked config with a bare
    `open`/`json.load` (`app.py:290-291`); `_on_hardware_import` and
    `_run_config_editor` call `ShiftService.link_hardware_config`
    (`app.py:255, 353` → `services/shift_service.py:101-125`, which raises on
    a copy or JSON error); `_on_hardware_remove` → `clear_hardware_link`
    (`:127-138`). A corrupt `setup.json` or an unwritable folder aborts the
    app.
  - `_update_loop` runs `ingest_raw_batch` + `update_dashboard` every
    50 ms unguarded (`:997-1006`): any exception there kills a running
    measurement.
- **Fix direction:** install a `sys.excepthook` that logs and shows the
  error instead of aborting; wrap the start/stop sequences in the
  controller so that stop always performs the ramp close, the CSV close and
  the timer stop; `except OSError` around the cleanup.

### B51 — A stale run on the Pico blocks reconnection after the application dies *(reported 2026-11-28)*
- **Intended:** `connect()`'s `V` handshake is a liveness check against the
  *wrong* firmware ("wrong board, old firmware or a bare Pico refuses the
  connection", README §6); a board left running by a previous session must
  be recoverable without unplugging it.
- **Current (by reading):** the firmware ignores every command except `E`
  while a measurement runs (`docs/PICO/firmware/v2.2/main.c:955-957`) and
  never looks at the USB connection: if the host dies mid-run (crash, kill,
  B50) core 1 keeps timing and core 0 keeps draining the ring into a closed
  port, indefinitely. The driver sends `V`, gets no answer within 0.5 s,
  logs "identity check failed: no valid 'V' reply … (not a PICO2DAQ
  board?)" and closes the port (`hardware/pico/pico_daq.py:217-239`) — no
  attempt to send `E` first. After any abort during a measurement the board
  cannot be connected until it is unplugged and replugged (which also resets
  the capacitor pins and the event-mode line to 000 / ME).
- **Fix direction:** on an unanswered `V`, send `E\n`, consume up to the
  `D`/`E` ack (the logic of `stop_timing`) and retry the handshake once;
  optionally stop the engine in the firmware when the CDC connection drops
  (`tud_cdc_n_connected()`).

### B52 — dt-scaled PIO generator: the reset phase is one tick longer than `Q` and the host mirror report *(reported 2026-11-28)*
- **Intended:** "the true-values preview, the applied configuration and the
  firmware's `Q` all report the same numbers" (README §2.1) *and* the
  waveform: `period = reset + settle + N·dt` with reset = RESET-LOW
  duration (docs/PICO/README.md, Timing model).
- **Current (by reading the PIO program):** in `ramp_control.pio` the
  `.wrap_target` precedes `mov x, isr side 0` (line 12), so RESET is held
  low for that `mov` **plus** `reset_pio` executions of `jmp x--` —
  `reset_pio + 1` ticks — before the 20-cycle settle. (The program's own
  footer states "Period = (Reset + 1) + 20 + N*10 PIO cycles".) The
  firmware reports `reset = ramp_reset_pio · div · 1e6/clk`
  (`main.c:982`) and `calculate_ramp_timing` mirrors it with
  `act_reset = reset_pio · dt_eff/10` (`hardware/pico/pico_daq.py:670`):
  both are one tick (dt/10) short of the hardware, and so are the
  `period_s` / `sample_frequency_hz` stored in the session, in the
  archive's `timing_settings` and in the AQR1 headers. The generator is
  selected whenever reset ≠ 5 µs and dt ≤ 100 µs — in markers mode for every
  T_int ≤ 100 µs with a reset other than 5 µs (the wizard's default reset
  field is 30 µs). Example: T_int = 50 µs, reset = 30 µs → reported
  230 µs/window (4348 Hz), generated 235 µs (4255 Hz): 2.2 % on every
  archived `timestamp` and time-ROI conversion (≈ 80 s over an hour).
- The transient-test programs account for this entry overhead explicitly
  (`pushed + 2`), the fixed-clock one has it immediate-coded; only the
  dt-scaled program is affected. Not scope-verified.
- **Fix direction:** make the three agree — either push `reset_pio − 2`
  (firmware change, version bump) or add the tick on both report sides.

### B53 — A failed SE/ME switch is never reported *(reported 2026-11-28)*
- **Intended:** "the electronics is switched to SE and back"
  (README §1) on mode selection; a rejected hardware command is an error.
- **Current (by reading):** `on_mode_switched` calls
  `manager.set_event_mode(...)` and discards the result
  (`controllers/setup_controller.py:245`);
  `HardwareManager.set_event_mode` returns `False` when a controller
  rejects the command or none is assigned (`hardware/core/hardware_manager.py:655-668`),
  and an exception from the driver is uncaught. The wizard then shows
  "Single Event Mode Active … operating in Single Event Mode"
  (`views/mode_window.py:100-107`), or proceeds to a multi-event
  measurement, with the electronics possibly still in the other mode.
- **Fix direction:** check the result, show it, and do not leave Step 1.

### B54 — Ramp publication failure: the temporary files are deleted after the user is told they remain *(reported 2026-11-28)*
- **Intended:** at save the ramp temp files move into
  `<workspace>/ramp/<measurement>/` (README §4.4); on failure "they remain in
  the workspace as temporary files" (the app's own message).
- **Current (by reading):** in `handle_save_data` an `OSError` from
  `_publish_ramp_files` only produces that warning
  (`controllers/measurement_controller.py:203-213`); the ZIP is then written
  **without** a `ramp` section and, on success, the cleanup loop removes
  `.active_run.ramp.ch1.bin`, `.ch2.bin` and the index temp
  (`:239-252`). The recording (up to ~29 GB/hour, HARDWARE_CONFIG §6.4) is
  lost and the archive has no pointer to it. `publish_ramp_files` moves the
  files one by one (`services/ramp_storage.py:724-730`), so a failure midway
  also leaves the channel pair split between two folders.
- **Fix direction:** skip the cleanup (and keep `_ramp_summary`) when
  publishing failed; publish all-or-nothing.

### B55 — Configuration validation gaps: connection block and pin count *(reported 2026-11-28)*
- **Intended:** "The file is validated completely at load time … structure,
  all cross-references, the limits against the driver's hardcoded physical
  limits, and the wiring. An invalid file is rejected with a popup listing
  every problem" (HARDWARE_CONFIG §2.6).
- **Current (reproduced with `hardware_config_from_dict` and
  `HardwareManager.load_config`):**
  - `connection.type` is never checked against the driver: a
    `pico_serial_v1` device declared with `{"type": "daqmx", "device":
    "Dev1"}` passes the loader. The registry factory then raises inside
    `_apply_config`, the exception is only logged and the device is silently
    missing (`hardware/core/hardware_manager.py:108-112`): the configuration
    "loads", its roles are unassigned and *Auto Connect* answers "device …
    not found in the loaded configuration". A non-numeric `baud_rate`
    (`"fast"`) also passes and fails at `serial.open()`.
  - A Pico with fewer than three declared `gain.pins` (one capacitor wired,
    the unused pins removed) passes the loader — `gain_max_pins` is only an
    upper bound — but `set_gpio_mask` insists on exactly three bits
    (`hardware/pico/pico_daq.py:395-403`): every *Apply Configuration* fails
    ("expected 3 boolean pin states") and raises `gain_state_unknown`.
- **Fix direction:** dry-instantiate each device through its factory at load
  and validate the connection block (type, `baud_rate` integer) there; pad
  the mask to the driver's pin count or reject the short list at load.

### B56 — `generate_udev_rules.py`: the documented `--map DEVICE_ID=SERIAL` form is ignored *(reported 2026-11-28)*
- **Intended:** "or use `--map DEVICE_ID=SERIAL` non-interactively"
  (HARDWARE_CONFIG §5.1; same in the tool's docstring and argparse help,
  example `--map pico_1=E6614C311B8B4D34`).
- **Current (by reading, reproduced with a fake sysfs holding two identical
  Picos):** the tool matches the *symlink* (`atomiqa/<id>`) against the map
  keys (`tools/generate_udev_rules.py:119-123`). With the documented form
  the mapping is silently ignored: with several identical boards plugged the
  tool falls into the interactive prompt (`EOFError` when stdin is not a
  terminal); only the undocumented `--map atomiqa/pico_1=<serial>` works. A
  `--map` argument without `=` raises a bare `ValueError`. The identifiers
  taken from the configuration are inserted into the rule line unescaped.
- **Fix direction:** key the map by the device id (accept both forms), parse
  it with a clear error, and validate/escape what goes into the rule.

### B57 — Run-integrity diagnostics never reach the user or the archive *(reported 2026-11-28)*
- **Intended:** "a non-zero count means the statistics ran over a gapped
  series" — "check the log after runs" (docs/PICO/FIRMWARE_AND_DRIVER.md
  §1.2); every measurement carries its own provenance (README §2.1).
- **Current (by reading):** conditions that invalidate or qualify a series
  are reported only through `logger.warning` on stderr: firmware ring
  overflows (`dropped=` → "the series has gaps",
  `hardware/pico/pico_daq.py:1217-1230`), resync-dropped bytes (`:1218-1223`),
  reader-thread deaths (B22), and a board running TEST firmware with
  **inverted reset polarity**, accepted on purpose with a warning
  (`:247-256`). The application is built `--windowed` (`build.py:26`) with
  log level WARNING on stderr: in the shipped build none of this is visible.
  Nothing of it is stored in the archive — `measurement_info` has no field
  for dropped words or resyncs — and the `firmware_version` written into
  archives and AQR1 headers is the configuration's free-text declaration
  (`controllers/measurement_controller.py:866`,
  `hardware/core/hardware_manager.py:805`), not the identity the handshake
  actually verified (`driver.identity`: version including a `-test` suffix,
  board id, clock).
- A measurement with thousands of missing samples, or one taken with an
  inverted reset, is indistinguishable from a clean one in the offline
  analysis and in the trend plot.
- **Fix direction:** return the diagnostics from `stop_measurement`
  (dropped words, resyncs, verified identity) into the session and archive
  them (`measurement_info.diagnostics`); warn at stop/save when non-zero;
  refuse or flag TEST-firmware boards; show the verified identity on the
  connection card.

### B58 — A pending crash-recovery temp is destroyed by the next START *(reported 2026-11-28)*
- **Intended:** "orphaned temporary files from a crash are offered for
  recovery on workspace load" (README §3 step 1) — data that was offered
  must stay recoverable until the user decides.
- **Current (by reading):** the offer is made only when the workspace is
  loaded or saved (`views/shift_config_widget.py:327-339`) and can be
  answered "No" to "Would you like to recover and save it to a zip file
  now?"; nothing else protects the files. The next measurement in that
  workspace opens `.active_run.csv.tmp` and `.active_run.json.tmp` with
  mode `"w"` (`controllers/measurement_controller.py:650, 661`) and
  `RampChannelWriter` truncates the ramp temps (`services/ramp_storage.py:221`):
  the crashed run's data disappears without a further word. The same
  happens when a second instance measures in the same workspace while the
  first one still runs.
- **Fix direction:** before starting, if temps of another run exist, offer
  the recovery again (or refuse); use run-specific temp names.

### B59 — The calibration slope/intercept are never applied *(reported 2026-11-28)*
- **Intended:** "Linear calibration of the amplitude axis: `value_calibrated
  = slope · value + intercept`" (HARDWARE_CONFIG §6.2); "Calibration
  applied successfully!" after *Apply Calibration*.
- **Current (by reading):** the dialog stores `calibration_slope/intercept`
  in the session (`views/running_window.py:1708-1710`); they are exported
  and re-loaded (`services/data_exporter.py:85-86`,
  `controllers/measurement_controller.py:360-361`) and used nowhere else —
  no table, plot, estimator or trend variable applies them (the live pC
  columns use the ADC range and capacitance instead). The feature is inert.
- **Fix direction:** apply it where documented (results tables, calibrated
  trend variables) or remove the control; README §6 already lists calibrated
  variables as an open point.

### B60 — The archive write is not atomic *(reported 2026-11-28)*
- **Intended:** a save replaces a measurement archive completely or not at
  all; *UPDATE FILE* must not be able to destroy the only copy.
- **Current (by reading):** `DataExporter.export_to_zip` opens the
  destination with mode `'w'` (`services/data_exporter.py:134`): an existing
  archive is truncated before anything is written. *UPDATE FILE* (and *Save
  As* onto an existing name) therefore rewrites the only copy non-atomically;
  a failure after the truncation (disk full while adding a multi-gigabyte
  `data.csv`) leaves a truncated ZIP and only logs "Failed to export to
  zip" — the UI shows "Failed to package and save measurement." and the data
  then exist only in memory (after a load + *UPDATE FILE* not even in a temp
  file). `update_analysis_in_zip` (temp file + `os.replace`) shows the
  intended pattern but is dead code (B17).
- **Fix direction:** write to `<name>.zip.tmp` in the same folder and
  `os.replace` it on success; keep a backup for in-place updates.

### B61 — The ADC input range used for volt/charge scaling leaks between contexts *(reported 2026-11-28)*
- **Intended:** after B23 the running window's scaling follows the range
  "applied during the run … from `hardware_settings.adc.input_range_volts`
  when an archive is loaded", with 0–5 V "the fallback for simulation and
  legacy files, where no range is known".
- **Current (by reading):** the scaling context is only ever *set*:
  `_on_applied_adc_range` (`views/running_window.py:149-156`); the session
  property emits only for non-`None` values (`models/session_model.py:145-152`)
  and `handle_load_data` sets it only when the archive carries a range
  (`controllers/measurement_controller.py:320-323`); config-less simulation
  never touches it. After a measurement with the NI card (e.g. ±0.2 V) or
  the Pico (0–3.3 V), loading a legacy CSV or a pre-range archive — or
  running a config-less simulation — keeps the previous span instead of the
  documented fallback: the pC columns, the charge axis and the channel-ROI
  bounds of that file are scaled with the wrong range (a legacy file loaded
  after a ±0.2 V run is shown 8× too small in pC).
- **Fix direction:** reset the context explicitly (emit on `None`) whenever a
  measurement starts or an archive is loaded whose range is unknown.

### B77 — Software ramp generator: the firmware can emit one pulse more per window than the mirror's N *(reported 2026-11-28)*
- **Intended:** `samples_per_window` from the driver's mirror is "the single
  source of truth" the ramp sink chunks on (README §4.4, B36): the generator
  must emit exactly that number of CONV_START edges per window.
- **Current:** on the software-generator path (`configure_ramp` sends plain
  `T` + `P` for dt > 100 µs with reset ≠ 5 µs) the firmware parses dt as
  float32 and rounds it twice (`main.c:1107-1115`, then
  `recompute_ramp_params` at `:560-562`, then the engine at `:795-796`), so
  its `dt_cycles` can be one or two below the mirror's. The pulse count is
  `int_cycles / dt_cycles` on both sides, so for an integration time lying
  in the small window just below a multiple of the mirror's dt the firmware
  produces **one interval more** than the mirror — the sink then chunks
  every window on the wrong N and the start/stop pairs are misaligned for
  the whole run (the B36 failure class). *Reproduced by emulating the
  firmware arithmetic:* dt = 100.1 µs, T_int = 1000.993 µs → mirror
  `samples_per_window = 10`, firmware emits 11 (same with dt = 100.7,
  101.1, 333.3 µs).
- Nothing detects it: the one-time `Q` check skips `pulses` on the software
  path and accepts `int` within `dt + 0.01 µs`
  (`hardware/pico/pico_daq.py:951, 965-972`) — the emulation shows that
  check passing for exactly this case.
- Reachability: needs a dt whose float32 image rounds low (≈ 40 % of the
  one-decimal values, see B62) *and* an integration time within about
  13 ns × n below n · dt — rare for hand-typed values, plausible for
  computed ones.
- **Fix direction:** as B62 (parse `double`, same epsilon on both sides,
  store dt as integer cycles); verify `pulses` on the software path too,
  and have `configure_ramp` fail when the mirror and the firmware disagree.

---

## LOW

### B13 — Frozen build resolves the Bragg/SOBP data against the CWD
- The hardware-config half of this entry is resolved: the config no longer
  lives beside the executable — it is loaded from the workspace by absolute
  path (B2's workspace mechanism), and the component library is located via
  `__file__` (`app.py:166-169`), which survives freezing.
- What remains: the FLUKA planning data is opened with CWD-relative paths
  (`controllers/setup_controller.py:39-40`, `"data/pristine"`, `"data/SOBP"`),
  while `build.py` packs `data/` into the bundle via `--add-data` (resolved
  against the bundle's `_internal` directory, not the CWD). In the frozen app
  the Bragg/SOBP curves therefore never load (`AnalysisService.load_bragg_data`
  logs "Could not load Bragg data" and returns empty — verified), and the
  physics planning page shows no data unless the app is launched from exactly
  the right directory.
- **Fix direction:** resolve the data directory against the bundle
  (`sys._MEIPASS` / the `__file__`-relative pattern already used for
  `hardware_library`) with the source tree as fallback.

### B14 — Legacy "starting time" recovery path is unreachable
- `_read_starting_time` looks for the `starting time :` marker in the first
  line (`controllers/measurement_controller.py:945-960`), but `load_file`
  rejects any first line that has neither the timing header nor a `timestamp`
  prefix (`core/load_file.py:97-103`), so the marker can never be found; the
  fallback is "now".
- **Fix direction:** either teach `_parse_csv_content` to tolerate a leading
  `starting time :` header or drop `_read_starting_time`.

### B17 — Dead code and housekeeping — **PARTIALLY FIXED**
- **Fixed earlier:** `ITimingController.get_timing_limits()` (never called)
  is removed — drivers expose hardcoded limits via `HARDWARE_LIMITS` / the
  registry, and the UI uses the declared envelope from the config.
- Still in the tree:
  - Superseded pre-refactor drivers `services/daq_interface.py`,
    `services/pico_serial_daq.py`, `services/pic_serial_daq.py` (referenced
    only by each other, not by the app) and `core/timing.py` (timing math
    moved into the PIC driver).
  - `AnalysisService.calculate_acf/calculate_pacf`
    (`services/analysis_service.py:77,107`) never called (ACF/PACF not wired
    into the running window; only MA + FFT are).
  - `AppController._on_stop_measurement` (`app.py:390`) is never connected.
  - `MeasurementController.calculate_results` contains an `if False:` block
    (`controllers/measurement_controller.py:1043`) that disables the
    auto-update of analysis results inside a saved ZIP
    (`DataExporter.update_analysis_in_zip`).
  - Duplicated `setCheckable(True)` calls in `views/mode_window.py:37-38,55-56`.
- **Fix direction:** delete the superseded modules and unused methods, remove
  the never-connected handler and the `if False:` block (or re-enable the
  ZIP auto-update deliberately), drop the duplicate calls.

### B29 — `data.csv` timestamps start at one sample period instead of zero *(reported 2026-09-27; renumbered from a duplicate B24)*
- **Intended:** the `timestamp` column holds "sample index divided by the
  sample frequency" (README §4.2) — the first sample of the measurement is
  t = 0.
- **Current:** `_write_data_to_file_object` increments the counter *before*
  writing each row (`controllers/measurement_controller.py:903,915`), so the
  first data row is at 1/freq and every timestamp is shifted by one period.
  Consistently, `handle_save_data` computes
  `timestamp_end = start + ptr/freq` (`controllers/measurement_controller.py:144-148`),
  one period past the last sample's own timestamp, so
  `measurement_info.timestamp_end` is inflated by one period. The sample-to-sample
  spacing (what time ROIs mostly use) is unaffected; the absolute time axis,
  the elapsed-time display of a loaded archive and the recorded end time are
  each off by one sample period.
- **Fix direction:** write `timestamp / freq` with the counter incremented
  *after* the row (or start at index 0), and use `(ptr - 1)/freq` for the
  end timestamp (both writers and the reader then agree).

### B62 — float32 parsing in the firmware's `T`/`P` handlers breaks the exact timing mirror by one cycle *(reported 2026-11-28)*
- **Intended:** "`T` floors the times to whole system-clock cycles in double
  precision … The host mirrors this" (docs/PICO/README.md, Timing model).
- **Current:** `sscanf(..., "%f,%f", ...)` and `"%f"` parse into `float`
  variables (`docs/PICO/firmware/v2.2/main.c:1080-1086, 1107-1115`) and
  `ramp_dt_us` is a `volatile float` (`:260`), although the comment above
  the `T` handler claims a double-precision match with the host. The host
  mirror floors the double `us · 150 + 1e-6`
  (`hardware/pico/pico_daq.py:142-150`). For typed values whose cycle count
  is an integer plus a rounding epsilon and whose float32 value rounds down,
  the firmware truncates one cycle (6.67 ns) lower than the mirror.
- *Reproduced* by emulating both arithmetics: `T` with 100.1 µs → host
  15015, firmware 15014 cycles; `P` with dt = 100.1, 100.7, 101.1, 333.3,
  1000.3, 2000.7, 10000.1 µs likewise. Scanned over one-decimal values:
  3980 of 9951 (40 %) between 5 and 1000 µs land one cycle below the mirror
  through `T`; in the software generator (dt in 100…2000 µs) 6008 values
  land one and 1592 two cycles low, because the firmware rounds the dt
  twice (`P` handler and again at run start). The `O`/`F`/`A`/`B` paths are
  immune (the host sends raw counts). The worst consequence is the pulse
  count mismatch of B77.
- **Fix direction:** parse into `double` (`%lf`), apply the same epsilon on
  both sides, make `ramp_dt_us` a double.

### B63 — When the block bootstrap fails, valid point estimates are zeroed while `N` keeps its value *(reported 2026-11-28)*
- **Current:** any exception in the bootstrap — e.g. `arch`'s
  `optimal_block_length`, which raises for series shorter than 10 samples —
  zeroes mean, variance, covariance and ȳ_D of the section but leaves
  `N = n` (`core/calc_stat.py:741-764, 1028-1049`). *Reproduced:* a
  10-sample record gives `var_cov N = 5, y_bar_d = 0, Covariance = 0` while
  the variance and autocovariance methods return ȳ_D ≈ 0.005. In the
  archive and in the trend plot the zeros are indistinguishable from
  computed values (`N ≠ 0` means "computed",
  `services/variable_catalog.py:138-142`). With exactly one resample
  (10 ≤ n < 20) the uncertainties are NaN (`np.std(ddof=1)` of one value)
  and are written as the non-standard JSON token `NaN`.
- **Fix direction:** keep the point estimates, set the uncertainties to 0/NaN
  with `n_bootstraps = 0`, and use `N = 0` only for a really not-computed
  section.

### B64 — Bootstrap bookkeeping displayed and archived wrongly *(reported 2026-11-28)*
- `refresh_result_ui` overwrites the computed count with a literal
  (`n_boots = 10000`, `views/running_window.py:1102`): "Number of
  Bootstraps" always reads 10000 although ⌈n/10⌉ resamples are drawn.
- `handle_save_data` archives `n_bootstraps = max(1, ⌈N/10⌉)`
  (`controllers/measurement_controller.py:184-186`): `1` when no results
  were computed at all (N = 0), where the field should be `null`
  (HARDWARE_CONFIG §6.2).

### B65 — The "Errors" column counts time-ROI-excluded samples as errors *(reported 2026-11-28)*
- `ingest_raw_batch` and `rebuild_accumulators` count `n_overflow_*` *after*
  the time-ROI masking (`models/data_model.py:378-382, 307-311`) and the live
  table shows it as "Errors" (`views/running_window.py:1911, 1930`). With a
  time ROI selecting 10 % of a run, the column reports the other 90 % as
  errors. **Fix direction:** count sentinel/negative samples before the
  time-ROI mask.

### B66 — The FFT dialog's "Reset" leaves two rows stale *(reported 2026-11-28)*
- `on_fft_analysis_reset` rebuilds `var_fft` with the keys N, Mean, Variance,
  Covariance, y_bar_d only (`views/running_window.py:1261-1267`); the `M`
  and `cov_var_ratio` labels created by `build_dynamic_ui` keep their
  previous values.

### B67 — `var_cov`: CH1 statistics come from the odd subsequence, CH2 from the even one *(reported 2026-11-28)*
- `calc_cov` uses `data_matrix_cov = y if idx == 0 else x`
  (`core/calc_stat.py:642`) with `y = channel_data[1::2]`,
  `x = channel_data[0::2]` (`:633-635`). Correct for `var_doublecov` (two
  channels), but for the single-channel successive covariance CH1's
  Mean/Variance are taken from the odd samples and CH2's from the even ones,
  while ARCHITECTURE §6.1 documents "statistics on the even subsequence".
  Statistically harmless; the two channels are not treated identically and
  the documentation is wrong for CH1.

### B68 — Loader and channel-plan validation gaps *(reported 2026-11-28)*
- The NI card's four exact input ranges are only checked against the ±10 V
  native span (`hardware/config/loader.py:729-736`): a declared ±1 V range
  passes the load and fails at *Apply Configuration*
  (`set_input_range`), against "validation is complete at load time".
- `adc.bits` is accepted in [1, 32] (`hardware/config/loader.py:309`) but
  `DataModel.configure_adc` raises above 20 (`models/data_model.py:56-57`):
  a `dummy_v1` device declaring 24–32 bits passes the load and aborts at
  START (unguarded, B50).
- `NIDAQmxAcquisition._resolve_terminals` rejects identical terminals only
  (`hardware/ni/ni_daqmx.py:278-283`): an RSE input on AI\<n+8\>, the
  negative input of a differential channel on AI\<n\>, or two RSE channels
  of one ADC pair (AI0/AI8, AI1/AI9, … HARDWARE_CONFIG §2.3) are accepted.
- `hardware_config.json` and `setup.json` are read with
  `encoding="utf-8"` (`hardware/core/hardware_manager.py:89`,
  `hardware/config/loader.py:72`, `services/shift_service.py`): a UTF-8 BOM
  (Windows Notepad, PowerShell) is rejected as invalid JSON.
- NaN/inf numbers pass the per-field checks (every comparison is false) and
  are caught only indirectly, for the timing parameters.

### B69 — Gain table: equal-capacitance combinations produce duplicate labels *(reported 2026-11-28)*
- `build_channel_gain_model` sorts the 2ⁿ combinations but never merges
  equal totals (`hardware/config/gain_model.py:97-112`). *Reproduced:*
  capacitors 100, 100, 560 pF give the labels
  `['1x', '1.15152x', '1.15152x', '1.35714x', '3.8x', '7.6x', '7.6x']`. The
  wizard shows duplicate entries and `option_by_label` always resolves the
  first, so the second combination (same capacitance, different pin) can
  never be selected or recorded.

### B70 — Documentation drift *(reported 2026-11-28)*
- 13 broken relative links (10 targets): README → `HARDWARE_CONFIG.md`
  (×3; the file is `docs/HARDWARE_CONFIG.md`) and
  `raspberry_copy/README.md` (folder git-ignored, absent);
  ARCHITECTURE → `../HARDWARE_CONFIG.md`, `../UDEV_RULES.md`;
  FIRMWARE_AND_DRIVER → `v2.2/*` (firmware folder is git-ignored, so the
  links fail in a fresh clone).
- The firmware version is stated four ways: `v2.2/main.c` is `"2.6"` (its
  header comment says 2.3), `docs/PICO/README.md` and
  `FIRMWARE_AND_DRIVER.md` say 2.5, `firmware/v2.2/README.md` says 2.2, the
  driver docstring says 2.5.
- HARDWARE_CONFIG §6.2 documents `rois_channel` as 0-based (`0 = CH1`); the
  code is 1-based (`core/data_utils.py:92-93` uses `ch − 1`; restored ROIs
  use `ch == 2` → CH 2, `views/running_window.py:2448`).
- README §4.4 names the published files `ch1.bin, ch2.bin`;
  `publish_ramp_files` keeps the temp names `.active_run.ramp.ch1.bin` /
  `.ch2.bin` (`services/ramp_storage.py:726-730`).
- "at exactly reset = 5 µs the reset line never asserts LOW": the no-ramp
  engine asserts it from sample 2 until the conversion ends (~2 µs,
  `main.c:410-414`), so for resets below ≈ 7 µs the settle is shorter than
  the documented 5 µs (≈ 3 µs at reset = 5 µs).
- FIRMWARE_AND_DRIVER: step 3 of the fixed-clock generator says the settle
  is "exactly 150 cycles" (line 157; the program and §1.3 say 300 = 2 µs),
  and §2.2 says "2.2 is required" three lines after "2.5 is the required
  firmware" (lines 369-370).
- `--oscilloscope` (`app.py:451`) is missing from README §7;
  `MicroDosimeter.spec` is a stale second build definition (old name, no
  `hardware_library`/`examples`) beside `build.py`; ARCHITECTURE §10 still
  lists B23 as open.

### B71 — `session.app_version` is overwritten from the file being loaded *(reported 2026-11-28)*
- `ShiftService.load_setup` (`services/shift_service.py:85`) and
  `handle_load_data` (`controllers/measurement_controller.py:366`) assign
  the workspace's / archive's `app_version` to the session. Every archive
  written afterwards (`services/data_exporter.py:69`) and every `setup.json`
  save records that stale version instead of the running one, although the
  field is documented as "Application version that recorded the
  measurement".

### B72 — `handle_load_data` restores the timing only partially *(reported 2026-11-28)*
- `timing_mode`, `ramp_dt_s` and `samples_per_window` are neither restored
  from `timing_settings` nor reset; for a plain-`timestamp` CSV
  `sample_freq` is 0 and `period_s` keeps the previous context's value. A
  re-save then writes the stale `timing_mode` / `period_s` into the archive,
  the running window's ramp-related state follows the previous context, and
  `data.csv` timestamps are regenerated with the 1 Hz fallback of
  `_write_data_to_file_object`.

### B73 — Offline import page inconsistencies *(reported 2026-11-28)*
- `display_workspace_info` reads the pre-3.0 `setup.json` keys
  (`hardware_settings`, `adc`, `channels.*.capacitance_pF`,
  `views/import_data_widget.py:248-279`): every current workspace shows
  "ADC Bits: N/A", "ADC Range: None", "CH1 Gain: N/A".
- *Open Workspace* on this page calls `ShiftService.load_setup`, which
  switches the application's active workspace and triggers the
  hardware-config load (with its popups) although the page is for offline
  analysis only; `load_setup`'s result is ignored and a failure is printed
  with `print`.
- `scan_workspace` sees only archives with `settings.json` at the ZIP root
  (`services/measurement_catalog.py:86`) while `load_file` accepts members
  in subfolders ("compressed by GNOME", `core/load_file.py:40-49`): such
  archives load individually but never appear in the browser or the trend
  plot. `load_file` also takes the *last* matching member of each kind.
- Cards are detached with `setParent(None)` and never deleted
  (`views/import_data_widget.py:313-316`).

### B74 — Simulator: restart race and forced single channel in config-less simulation *(reported 2026-11-28)*
- `HardwareService.start_receiving` clears `_stop_event` *before* stopping
  the previous simulator thread (`services/hardware_service.py:43, 82-84`).
  With a simulated period longer than about 4 s the old thread is still
  sleeping when the 2 s join expires; the event is then left set and the
  new thread exits at once. *Reproduced:* period 6 s → *STOP* blocks the UI
  for 2.0 s and the restarted run receives 0 samples (0.2 s period: 7).
- Related to B21: in config-less simulation *Apply Configuration* sets
  `num_active = 1` (`controllers/setup_controller.py:135-136`), so
  `session.multiple_channel` becomes False — the `-c` flag is ignored and
  CH2 is never simulated.

### B75 — Simulated runs are archived as if they had been measured *(reported 2026-11-28)*
- `build_settings_dict` has no "simulated" marker. With `-s` / *Simulate*
  and a loaded workspace the synthetic data are archived together with the
  real bench's `hardware_settings`, config hash and embedded configuration;
  without a config the archive merely lacks them. Nothing distinguishes test
  data from measurements in the workspace browser or the trend plot.
  Simulation cannot be switched off within a session (the button has no
  toggle).

### B76 — Smaller robustness and performance items *(reported 2026-11-28)*
- `_verify_applied_ramp` passes when `Q` is unanswered or unparsable
  (`hardware/pico/pico_daq.py:932-934, 983-985`), and its tolerance (0.01 µs;
  `dt + 0.01` for the software generator, `:951`) is wider than one clock
  cycle (6.67 ns): it cannot see a one-cycle or one-interval error.
- The results-panel FFT does not remove the mean
  (`services/analysis_service.py:161-166`) while `one_sided_psd` does: the DC
  leakage skirt dominates the plot's auto-range and the same data looks
  different in the FFT analysis dialog.
- `_sanitize_number` silently drops characters
  (`views/time_window.py:594-600`): "1,5" becomes "15", "1e-3" becomes "13";
  metadata fields with invalid text keep the previous value without a hint
  (`controllers/setup_controller.py:461-482`).
- `f"Failed to import data:\\n{e}"` prints a literal `\n`
  (`controllers/setup_controller.py:650`).
- `devices_summary` stores the absolute `config_path`
  (`hardware/core/hardware_manager.py:799`) where HARDWARE_CONFIG §6.1 shows
  the file name.
- `analysis_presets.json`: a hand-edited preset without `name` raises
  `KeyError` in `_populate_presets` (`views/multi_analysis_dialog.py:781`);
  the raw-counts mixing warning compares capacitance and bits but not the
  ADC input range (`services/multi_analysis_service.py:213-223`).
- `RunningWindow.close_event` skips the stop while no sample has arrived yet
  (`views/running_window.py:2557`): closing during a virtual-acquisition
  bench test leaves the timing device running (→ B51).
- Performance: `DataModel` keeps 64 bytes per sample in four doubling arrays
  with no bound (≈ 11 GB per hour at 50 kS/s);
  `_write_data_to_file_object` formats every sample in Python on the UI
  thread (`controllers/measurement_controller.py:1026-1067`);
  `fill_result_table` re-creates 20 `QTableWidgetItem` on every 50 ms tick
  (`views/running_window.py:1869-1930`); `rebuild_accumulators` re-runs on
  every settings change, including a unit switch.
- The dependencies are unpinned (`pyproject.toml` has no version
  constraints for PyQt6, pyqtgraph, numpy, `arch`, `nidaqmx`), although the
  slot-abort behaviour of B50, the plotting calls and the numerical results
  depend on the installed versions.
- FFT analysis dialog peak panel: `_populate_peak_panel`'s docstring says
  "Everything starts selected" while the code (and README §2.3) start every
  peak unchecked; the summary's "N selected" counts checked rows regardless
  of the variance filter, whereas `_checked_peaks` archives only rows that
  are checked *and* not hidden by that filter — the archived list can be
  shorter than the summary states (`views/fft_analysis_dialog.py:904-925,
  940-946, 977-990`).
- `tests/helpers.py` hand-copies the driver descriptors (e.g. a 16-bit NI,
  a 4360 µs dt bound) instead of `registry_descriptors()` — the drift
  pattern already noted in B36/B40.
- Firmware command parsing at the trust boundary (manual/bench use; the
  driver never sends such input): `%lu` accepts a leading minus, so
  `O 15,0,10,-1` wraps to `ULONG_MAX`, passes `pl >= 1` and stores
  4 294 967 295 pulses (`main.c:1131-1133`, likewise `F`, `A`, `B`); lines
  longer than 63 characters are silently truncated and the prefix executed
  (`:1358, 1371-1373`).
- If the ring is full when the engine pushes the end-of-stream marker, the
  marker itself is dropped (`ring_push`'s result is ignored,
  `main.c:438, 614, 673, 855`): core 0 never sees it, answers `E` after its
  full timeout, and the driver reports "no end-of-stream marker … device
  stalled or unplugged?" after waiting period + 3 s although the engine
  did stop.
- `_validate_ramp_dt_us` enforces only the upper bound (0 < dt ≤ 10 s,
  `hardware/pico/pico_daq.py:498-505`); the declared 1 µs minimum of
  `HARDWARE_LIMITS` is not checked at layer 1 (only the wizard's envelope
  stops dt < 1 µs, which on the PIO path would clock the NI card above
  1 MS/s).
- B17 additions: `services/hardware_service.py:238` (`SimulatedDevice`),
  `RunConfigWidget.save_configuration` (empty), the commented-out
  `RingBuffer` class (`views/running_window.py:2580-2655`), the legacy
  `IDataAcquisition.arm` / `calculate_actual_timing_us` hooks.

### B78 — PIO output latch is never cleared between runs: possible spurious first CONV_START edge after a stop mid-pulse *(reported 2026-11-28; not verified on hardware)*
- **Intended:** no edges during reset or settle, and the first CONV_START
  edge after the timing start is the first sample of window 0
  (FIRMWARE_AND_DRIVER §1.5; the alignment guarantee of B24).
- **Current (by reading only — it rests on RP2350 PIO semantics that could
  not be checked here):** a run is stopped at an arbitrary instant. If a
  state machine is disabled while CONV_START is in the high half of a pulse
  (25–50 % of stops), its output latch stays at 1: nothing in the firmware
  clears it (`main.c` never calls `pio_sm_set_pins*`; in SDK 2.3.0
  `pio_sm_init` and `pio_sm_set_consecutive_pindirs` do not write pin
  levels). The hand-back drives the pad low through the SIO
  (`gpio_put(PIN_CONV_START, 0)`, `main.c:605-611`), but the next run on
  the same PIO block claims the pad again (`pio_gpio_init`, `:583-584`):
  the line would go HIGH at the pin claim, stay HIGH through the reset and
  settle phases, and the first `set pins, 1` would produce no edge. An
  armed NI card then records one spurious rising edge before the train and
  only N−1 real edges in window 0: window 0 holds an idle-level sample taken
  during the reset and loses its last edge (the first stop sample); windows
  from 1 on are aligned. In markers mode that is one garbage first row, in
  ramp mode window 0 is shifted by one sample.
- **Fix direction:** confirm on the bench (stop during a pulse's high phase
  with the NI task armed, inspect window 0); then drive both pins low
  through the PIO before enabling the state machine
  (`pio_sm_set_pins_with_mask` after `pio_sm_init`) or at the hand-back.
