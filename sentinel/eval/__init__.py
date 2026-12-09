"""Evaluation dataset, planted-error generator and metrics (Step 5)."""

from sentinel.eval.loader import EvalDataError, EvalSet, load_eval_set, parse_items, validate_items
from sentinel.eval.schema import Category, EvalItem, Expected, Fact

__all__ = ["Category", "EvalDataError", "EvalItem", "EvalSet", "Expected", "Fact",
           "load_eval_set", "parse_items", "validate_items"]
