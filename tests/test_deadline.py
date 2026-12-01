"""时间围栏：到点未识别完的材料降级为缺失，整案落到建议补材。"""

import time

from engine.evaluator import evaluate_case
from engine.pipeline import _deadline_exceeded_observation
from vision import vlm


def test_deadline_observation_routes_to_more_info() -> None:
    observation = _deadline_exceeded_observation("M1", [])
    assert observation["provided"] is False
    assert observation["diagnostics"]["deadline_exceeded"] is True

    case = {"case_id": "deadline-case", "applicant": {}, "materials": [observation]}
    result = evaluate_case(case)
    assert result.decision == "建议补材"


def test_deadline_shrinks_timeout_then_expires() -> None:
    try:
        vlm.set_deadline(time.time() + 0.4)
        assert 1 <= vlm._deadline_timeout(120) <= 120
        time.sleep(0.5)
        raised = False
        try:
            vlm._deadline_timeout(120)
        except vlm.VisionError as error:
            raised = vlm.DEADLINE_EXCEEDED_MESSAGE in str(error)
        assert raised
    finally:
        vlm.set_deadline(None)
