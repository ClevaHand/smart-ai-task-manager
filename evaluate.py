import argparse
import json
from pathlib import Path

from sklearn.metrics import accuracy_score, classification_report, confusion_matrix
from sklearn.model_selection import train_test_split

from model import LABELS, classifier, read_tasks


def evaluate():
    tasks = read_tasks()
    train, test = train_test_split(
        tasks, test_size=0.3, random_state=42,
        stratify=tasks["category"] + "/" + tasks["priority"],
    )
    result = {"training_examples": len(train), "test_examples": len(test), "models": {}}
    for target, labels in LABELS.items():
        pipeline = classifier().fit(train["task"], train[target])
        predicted = pipeline.predict(test["task"])
        result["models"][target] = {
            "accuracy": accuracy_score(test[target], predicted),
            "classification_report": classification_report(
                test[target], predicted, labels=labels, output_dict=True, zero_division=0,
            ),
            "confusion_matrix": {
                "labels": labels,
                "rows_actual_columns_predicted": confusion_matrix(
                    test[target], predicted, labels=labels,
                ).tolist(),
            },
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate both task classifiers on held-out tasks.")
    parser.add_argument("--output", type=Path, help="Also save the report to a JSON file.")
    args = parser.parse_args()
    report = json.dumps(evaluate(), indent=2)
    if args.output:
        args.output.write_text(report + "\n", encoding="utf-8")
    print(report)
