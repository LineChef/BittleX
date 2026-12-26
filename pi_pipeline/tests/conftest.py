"""Shared test fixtures. No network, no audio, no API key."""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
import types
from pathlib import Path

# Before anything from pi_pipeline is imported (config.py loads the repo .env at import, without overriding what is already set): the whole run gets its own home folder
# and memory paths, so no test can write to the developer's real data. 2026-11-01: a run wrote a fake exploration into ~/Desktop/G2Memory/memory/experiences.jsonl,
# touched the facts' recall times in g2_memory.db (the .env points G2_MEMORY_DB / G2_EXPERIENCES there) and rewrote ~/.local/share/g2/goal_state.json.
_SANDBOX = tempfile.mkdtemp(prefix="g2_tests_")
atexit.register(shutil.rmtree, _SANDBOX, True)
os.environ["G2_TASK_SCOPE_STRICT"] = "1"                    # a task that changes a setting it did not declare fails its test (util/task_scope.py)
os.environ["G2_COMMAND_LOG"] = "off"                  # no command log in tests (link/command_log.py; its own test points it at a temp file)
os.environ["G2_CLAW_LOG"] = "off"                        # no claw log in tests (link/claw_log.py; its own test points it at a temp file)
os.environ["G2_SNAG_LOG"] = "off"                        # no snag log in tests (gait/snag_watch.py; its own test points it at a temp file)
os.environ["G2_NAV_LOG"] = "off"                         # no navigation-look log in tests (behavior/nav_look.py; its own test points it at a temp file)
os.environ["G2_MEMLOG"] = "off"                         # no memory sampler thread in tests (diag/memlog.py; its own tests pass explicit paths)
os.environ["HOME"] = os.path.join(_SANDBOX, "home")
os.makedirs(os.environ["HOME"], exist_ok=True)
for _key, _name in (("G2_MEMORY_DB", "g2_memory.db"), ("G2_MEMORY_CALL_LOG", "memory_calls.jsonl"), ("G2_EXPERIENCES", "experiences.jsonl")):
    os.environ[_key] = os.path.join(_SANDBOX, _name)

import pytest  # noqa: E402

from pi_pipeline.config import Settings  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate_api_log(tmp_path, monkeypatch):
    """The Claude API call log goes to a per-test tmp file, never the developer's ~/.local/share/g2."""
    monkeypatch.setenv("G2_API_LOG", str(tmp_path / "api_calls.jsonl"))
    monkeypatch.setenv("G2_ROOM_LIGHT_LOG", str(tmp_path / "room_light.jsonl"))    # the room-light log (vision/room_light.py)
    monkeypatch.setenv("G2_TURN_LOG", str(tmp_path / "turn_log.jsonl"))          # the chase's turn log, likewise
    monkeypatch.setenv("G2_DECISION_LOG", str(tmp_path / "decision_log.jsonl"))  # and its decision log
    monkeypatch.setenv("G2_DECISIONS_LOG", str(tmp_path / "decisions.jsonl"))    # the one decision log (pi_pipeline/decisions.py)
    monkeypatch.setenv("G2_WALL_FINDER", "blocks")        # the older tests draw pictures for the block reader; the line finder's own tests turn it on (test_wall_line.py)
    monkeypatch.setenv("G2_WALL_LINE_LOG", str(tmp_path / "wall_line.jsonl"))    # the log-only trial of the new wall finder (vision/wall_line.py)
    monkeypatch.setenv("G2_WALL_TURNS_LOG", str(tmp_path / "wall_turns.jsonl"))  # the global wall rules' reaction log (behavior/wall_rules.py)


@pytest.fixture(autouse=True)
def _isolate_voice_module_stamp(tmp_path, monkeypatch):
    """The "voice module set to English a moment ago" marker is per test, never the developer's ~/.local/share/g2."""
    monkeypatch.setenv("G2_VOICE_MODULE_STAMP", str(tmp_path / "voice_module_applied"))
    from pi_pipeline.voice import restart_notice
    monkeypatch.setattr(restart_notice, "_quiet_until", 0.0)        # no test inherits another's start-up silence
    monkeypatch.setenv("G2_COMMAND_AUDIO_DIR", str(tmp_path / "command_audio"))   # command recordings (voice/command_audio.py)


@pytest.fixture(autouse=True)
def _no_speaker_sounds(monkeypatch):
    """Tests never play a sound on the developer's speakers (the exploration fanfare came out of the Mac during a test run, 2026-10-09)."""
    monkeypatch.setenv("G2_SPEAKER_SOUNDS", "0")
    monkeypatch.delenv("G2_VOLUME", raising=False)              # the tests hear the default global volume, whatever the .env says


@pytest.fixture(autouse=True)
def _isolate_diag_logs(tmp_path, monkeypatch):
    """Any test that exercises a CLI `main()` (doctor, check_serial, voice, ...)
    may start a real `diag` session -- redirect it to a per-test tmp dir so the
    suite never writes to the developer's actual ~/g2_logs."""
    monkeypatch.setenv("G2_LOG_DIR", str(tmp_path / "g2_logs"))
    monkeypatch.setenv("G2_ROAM_PROGRESS_LOG", str(tmp_path / "roam_progress.jsonl"))   # the per-roam progress record (gait/progress_watch.py)
    monkeypatch.setenv("G2_SAG_LOG", str(tmp_path / "sag_events.jsonl"))          # the sag and idle-stand logs (gait/sag_log.py) never reach the developer's real files
    monkeypatch.setenv("G2_STAND_EPISODE_LOG", str(tmp_path / "stand_episodes.jsonl"))
    monkeypatch.setenv("G2_FALL_DIR", str(tmp_path / "falls"))                 # a test that makes a fall record (the stand guard's, the throw's, the stand-up's) never writes into the real falls folder
    monkeypatch.setenv("G2_CLAW_FLIP_DIR", str(tmp_path / "claw_flip"))        # the self-righting's tally and per-fall lines (behavior/self_right.py) never reach the real ~/g2_runs/claw_flip
    from pi_pipeline.behavior import self_right
    monkeypatch.setattr(self_right, "START_GRACE_S", 0.0)                       # a goal that ends on a made-up fall does not wait 3 real seconds for a recovery no guard starts (its own tests set it)


@pytest.fixture
def cfg(tmp_path):
    """A Settings pointed at a temp DB, with a fake API key so Conversation builds."""
    s = Settings()
    over = {
        "anthropic_api_key": "sk-test",
        "memory_db_path": str(tmp_path / "mem.db"),
        "memory_max_facts": 5,
        "memory_recall_exchanges": 2,
        "history_turns": 2,
        "claude_max_tokens": 100,
        "usage_path": "",                 # tests never write usage counts into the real home folder
    }
    for k, v in over.items():
        object.__setattr__(s, k, v)
    return s


class Block:
    """Stand-in for an anthropic content block."""

    def __init__(self, type, **kw):
        self.type = type
        self.text = kw.get("text", "")
        self.name = kw.get("name", "")
        self.id = kw.get("id", "")
        self.input = kw.get("input", None)
        for k, v in kw.items():                   # any other field a test passes (e.g. a thinking block's signature)
            if k not in ("text", "name", "id", "input"):
                setattr(self, k, v)


class Resp:
    def __init__(self, *blocks, stop_reason="end_turn"):
        self.content = list(blocks)
        self.stop_reason = stop_reason


@pytest.fixture
def fake_anthropic(monkeypatch):
    """Patch anthropic.Anthropic; `set_reply(Resp(...))` controls the next call.
    Returns a recorder with `.calls` (kwargs of each messages.create call)."""
    import anthropic

    rec = types.SimpleNamespace(calls=[], _next=Resp(Block("text", text="ok")))

    def _create(**kw):
        # snapshot messages: conv._history is mutated (assistant reply appended)
        # right after this returns, so a live reference would mislead assertions
        rec.calls.append({**kw, "messages": [{**m, "content": list(m["content"]) if isinstance(m["content"], list) else m["content"]}
                                                   for m in kw["messages"]]})
        return rec._next() if callable(rec._next) else rec._next

    fake = types.SimpleNamespace(messages=types.SimpleNamespace(create=_create))
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: fake)
    rec.set_reply = lambda r: setattr(rec, "_next", r)
    return rec


@pytest.fixture(autouse=True)
def _no_shutter_sound(monkeypatch):
    """Tests never play the picture click through the dev machine's speaker (tests that check it patch `shutter.play`)."""
    monkeypatch.setenv("G2_SHUTTER", "off")


@pytest.fixture(autouse=True)
def _no_autolog(monkeypatch, tmp_path_factory):
    """Tests never write automatic run logs into the real ~/g2_runs/auto (the autolog tests turn it on and point it at a temp folder)."""
    monkeypatch.setenv("G2_AUTOLOG", "off")
    monkeypatch.setenv("G2_STAND_RAMP_S", "off")    # the stand-up ramp adds ~0.8 s of setup pause that timing tests count; its own tests turn it back on
    monkeypatch.setenv("G2_TRANSITION_RAMP_S", "off")    # the same for the eased transition into a skill (link/transitions.py)


@pytest.fixture(autouse=True)
def _one_frame_per_survey_picture(monkeypatch):
    """Survey pictures take extra frames and keep the sharpest on the Pi; tests that count camera calls take one (the best-of-three test sets it itself)."""
    from pi_pipeline.vision.exploration_pictures import ExplorationPictureSaver
    monkeypatch.setattr(ExplorationPictureSaver, "_extra_frames", 0)


@pytest.fixture(autouse=True)
def _no_wake_log(monkeypatch):
    """Tests never write into the real wake-trigger log (its own tests point it at a temp file)."""
    monkeypatch.setenv("G2_WAKE_LOG", "off")


@pytest.fixture(autouse=True)
def _no_body_state_or_speech_cache(monkeypatch):
    """Tests never write G2's real body-state file or speech cache (their own tests point them at temp paths)."""
    monkeypatch.setenv("G2_BODY_STATE", "off")
    monkeypatch.setenv("G2_SPEECH_CACHE", "off")


@pytest.fixture(autouse=True)
def _no_floor_question(monkeypatch):
    """The voice loop asks which floor he is on before an exploration (voice/loop.py `_ask_floor`); tests turn it on themselves."""
    monkeypatch.setenv("G2_FLOOR_PROMPT_S", "0")


@pytest.fixture(autouse=True)
def _basket_v1_unless_asked(monkeypatch):
    """The basket tests written before 2026-11-28 check the version 1 moves and approach; the version 2 tests (test_basket_v2.py) set version 2 themselves."""
    monkeypatch.setenv("G2_BASKET_MOVES", "v1")
    monkeypatch.setenv("G2_RETRIEVAL_APPROACH", "v1")


OLD_SCALE_TEST_MODULES = ("test_basket_lineup", "test_basket_circle", "test_basket_run", "test_basket_goal")


@pytest.fixture(autouse=True)
def _basket_old_tub_scale(request, monkeypatch):
    """The basket tests written before 2026-11-28 give the tub's distance in the old claw-down reading's scale (16 inches was the shot, 9.8 the confirm look). Since then the targets are true inches, each the old value converted
    (vision/basket_finder.true_from_old; checked equal decision for decision on 277 run pictures), so those tests run with the old values and no conversion of the goal's learned standoff; test_basket_v2.py tests the true-inch ones."""
    if request.node.module.__name__.split(".")[-1] not in OLD_SCALE_TEST_MODULES:
        return
    from pi_pipeline.behavior import basket_lineup as bl
    from pi_pipeline.behavior import basket_run as br
    from pi_pipeline.vision import basket_finder as bf
    monkeypatch.setattr(bl, "CLOSE_TOL_RATIO", 1.0)                    # the old-scale tests are symmetric (the shot's near side is stricter since 2026-11-29: test_basket_lineup.py tests that)
    for k, v in {"TARGET_IN": 16.0, "DIST_TOL_IN": 2.5, "BUFFER_IN": 6.0, "CLOSE_MARGIN_IN": 2.0, "FAR_IN": 30.0, "CONFIRM_READING_IN": 10.0, "CONFIRM_TOL_IN": 3.0}.items():
        monkeypatch.setattr(bl, k, v)
    for k, v in {"CIRCLE_RADIUS_IN": 16.0, "CIRCLE_MIN_IN": 10.0, "CIRCLE_TIGHT_NEAR_IN": 12.0, "CIRCLE_START_IN": 11.0, "CIRCLE_START_TOL_IN": 8.0, "CIRCLE_START_MIN_IN": 8.0,
                 "CIRCLE_FIND_FAR_IN": 22.0, "CIRCLE_TAPE_GUARD_IN": 12.0, "CIRCLE_BAND_IN": (12.0, 22.0), "CIRCLE_RADIUS_GAIN": 2.0}.items():
        monkeypatch.setattr(br, k, v)
    monkeypatch.setattr(bf, "true_from_old", lambda x: x)
    monkeypatch.setattr(bf, "true_span", lambda x: x)


@pytest.fixture(autouse=True)
def _no_basket_ledgers(monkeypatch, tmp_path):
    """Tests never write the real basket move and pick ledgers or the owner's verdicts (behavior/basket_ledger.py, basket_verdicts.py)."""
    monkeypatch.setenv("G2_BASKET_LEDGER_DIR", str(tmp_path / "basket_ledger"))
    monkeypatch.setenv("G2_BASKET_VERDICTS", str(tmp_path / "basket_verdicts.jsonl"))


@pytest.fixture(autouse=True)
def _no_mac_embed(monkeypatch, tmp_path):
    """Tests run with the Mac embedder off (G2_MAC_EMBED unset) and its call log in tmp_path (vision/mac_embedder.py); a test that wants the Mac sets the switch itself."""
    monkeypatch.delenv("G2_MAC_EMBED", raising=False)
    monkeypatch.delenv("G2_POSE2PAW", raising=False)        # the Pose2Paw master switch (pose2paw_switch.py) is off in every test unless the test turns it on
    monkeypatch.setenv("G2_MAC_EMBED_LOG", str(tmp_path / "mac_embed_log.jsonl"))
    monkeypatch.setenv("G2_PERF_LOG", str(tmp_path / "perf_log.jsonl"))


@pytest.fixture(autouse=True)
def _no_detection_log(monkeypatch):
    """Tests never write detection logs into the real ~/g2_runs/detections."""
    monkeypatch.setenv("G2_DETECTION_LOG", "off")


@pytest.fixture(autouse=True)
def _no_attachment(monkeypatch, tmp_path):
    """Tests run with attachment none unless they set one: the machine's G2_ATTACHMENT and ~/.local/share/g2/attachment.json are ignored."""
    monkeypatch.delenv("G2_ATTACHMENT", raising=False)
    monkeypatch.setenv("G2_ATTACHMENT_FILE", str(tmp_path / "attachment.json"))


@pytest.fixture(autouse=True)
def _review_page_folders(tmp_path, monkeypatch):
    """The review page's folders (tools/g2_review_base.py) are in the test's own folder. The module is loaded once for all tests, so without this a test that only sets HOME would share
    one folder with the others, and the training folder would be the real one. A test that wants others sets them itself."""
    tools = Path(__file__).resolve().parents[2] / "tools"
    if str(tools) not in sys.path:
        monkeypatch.syspath_prepend(str(tools))
    import g2_review_base as base
    pics = tmp_path / "Desktop" / "G2Memory" / "g2_pictures"
    for name, folder in (("CACHE", pics / "explore"), ("WALL_CACHE", pics / "wall"), ("PICS_ROOT", pics), ("RECOG_ROOT", pics / "recognition_sets"),
                         ("PROMOTED", tmp_path / "training_data" / "exploration" / "promoted")):
        monkeypatch.setattr(base, name, folder)
    monkeypatch.setattr(base, "FILTER_PYTHON", tmp_path / "no-python")            # a test that hides the filter's libraries must not find them in the real pipeline folder
