"""Versioned EXP07 classroom policy; student datasets do not imply a universal mAP target."""
from __future__ import annotations

from .config import Settings, load_yaml


def validate_course(course: dict) -> None:
    if course.get('experiment_code') != 'EXP07' or not course.get('version'):
        raise ValueError('EXP07 requires a versioned course definition')
    if sum(course.get('weights', {}).values()) != 70 or sum(course.get('teacher_weights', {}).values()) != 30:
        raise ValueError('EXP07 requires automatic 70 + teacher 30 points')
    if sum(item.get('max_score', 0) for item in course.get('automatic_rubric', [])) != 70:
        raise ValueError('EXP07 automatic rubric must total 70')
    rubric = course.get('teacher_rubric', [])
    if {item.get('id') for item in rubric} != {'annotation', 'recognition', 'analysis'} or any(item.get('max_score') != 10 for item in rubric):
        raise ValueError('EXP07 requires three ten-point teacher criteria')
    choices = [q for q in course.get('answers', []) if q.get('kind') == 'choice']
    if len(choices) != 5 or any(q.get('correct') not in {o.get('id') for o in q.get('options', [])} for q in choices):
        raise ValueError('EXP07 requires five valid objective questions')
    split = course.get('split', {})
    if any(not 0 < split.get(k, 0) < 1 for k in ('train', 'validation', 'test')) or abs(sum(split[k] for k in ('train', 'validation', 'test')) - 1) > 1e-9:
        raise ValueError('EXP07 requires positive train/validation/test fractions totaling one')


def prepare_course(settings: Settings) -> dict:
    course = load_yaml(settings.rule_file('EXP07'))
    validate_course(course)
    return course
