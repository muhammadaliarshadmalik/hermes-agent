from bench.continual import training_trials
from bench.tasks.procedural_continual import TRAINING


def test_training_trials_repeat_each_labeled_case():
    trials = training_trials(3)

    assert len(trials) == len(TRAINING) * 3
    assert [(case.name, repeat) for case, repeat in trials] == [
        (case.name, repeat) for repeat in (1, 2, 3) for case in TRAINING
    ]
