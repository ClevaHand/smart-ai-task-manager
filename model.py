from functools import lru_cache
from pathlib import Path

import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

CATEGORIES = ("Education", "Health", "Personal", "Work")
PRIORITIES = ("High", "Medium", "Low")
LABELS = {"category": CATEGORIES, "priority": PRIORITIES}


def read_tasks():
    return pd.read_csv(Path(__file__).with_name("data") / "tasks.csv")


def classifier():
    return make_pipeline(
        TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True),
        LogisticRegression(C=5, max_iter=1000, random_state=42),
    )


@lru_cache(maxsize=1)
def trained_models():
    tasks = read_tasks()
    return {target: classifier().fit(tasks["task"], tasks[target]) for target in LABELS}


def predict(task):
    return {
        target: pipeline.predict([task])[0]
        for target, pipeline in trained_models().items()
    }
