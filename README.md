# Checdis

Checdis is a mobile-first Flask task manager with an installable home-screen experience. Users create accounts with private task lists. It predicts task categories and priorities, suggests deadlines and stores tasks in SQLite.

## Run locally

Use Python 3.11 or newer.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m flask --app app run
```

On Windows, activate the environment with `.venv\Scripts\Activate.ps1` in PowerShell. Open [Checdis](http://127.0.0.1:5000). On a supported mobile browser, use the browser menu to add Checdis to your home screen.

The first account created in an existing database receives its previously saved tasks. New accounts only see tasks they create.

Type a task and select **Analyze task** to preview its predictions. You can edit them in **Task details** before saving. **Add task** also predicts any fields you leave on Auto-detect. Edit, complete, reopen or delete tasks from the dashboard. Filter by status, category or title.

| Example | Category | Priority | Deadline |
| --- | --- | --- | --- |
| Submit my Python assignment tomorrow | Education | High | Tomorrow |
| Study machine learning | Education | Medium | In 3 days |
| Organize project files | Personal | Low | In 7 days |

## How it works

- Pandas reads 240 hand-labeled English task examples from [data/tasks.csv](data/tasks.csv). Scikit-learn trains two independent Logistic Regression classifiers on word and phrase TF-IDF features. The app fits them from the CSV and caches them in memory.
- The deadline parser recognizes ISO dates, today, tonight, tomorrow, the day after tomorrow, weekdays, and phrases such as “in 3 days” and “in 2 weeks.” It otherwise estimates 1, 3 or 7 days for high, medium or low priority. The deadline can be edited or removed.
- Recommendations rank open tasks by overdue and imminent deadlines first, then by priority and deadline. Completed tasks drop out of the recommendations.

Set `TASK_TIMEZONE` to an IANA time zone to change the default of `Africa/Lagos`. Set `TASK_DATABASE` to use another database location. The default is `instance/tasks.sqlite3`. For an HTTPS deployment, set a stable random `TASK_SECRET_KEY` and set `TASK_COOKIE_SECURE=true` so session cookies are sent only over HTTPS.

## Model evaluation

```sh
python evaluate.py --output evaluation.json
```

The evaluation uses a reproducible, jointly stratified 70/30 split with 168 training tasks and 72 held-out tasks. Each vectorizer is fitted on the training split. The report includes per-class precision, recall and F1, macro and weighted averages, and both labeled confusion matrices.

| Model | Accuracy | Macro precision | Macro recall | Macro F1 |
| --- | ---: | ---: | ---: | ---: |
| Category | 77.8% | 78.0% | 77.8% | 77.8% |
| Priority | 91.7% | 92.2% | 91.7% | 91.7% |

The held-out examples come from the hand-written starter dataset. These scores measure performance on that dataset. Real tasks can vary in phrasing and in what counts as high priority.

## Docker

```sh
docker build -t smart-ai-task-manager .
docker volume create smart-task-data
docker run --rm -p 127.0.0.1:8000:8000 -v smart-task-data:/data smart-ai-task-manager
```

Open [Checdis](http://127.0.0.1:8000). The named volume keeps tasks across container restarts. The container runs Gunicorn with two workers and a non-root user. Set `TASK_SECRET_KEY` to a stable random value if form sessions need to survive restarts. Each account has a private task list. For a public deployment, set a strong persistent `TASK_SECRET_KEY`, enable `TASK_COOKIE_SECURE=true`, and configure durable database storage.

## References

- [Scikit-learn TF-IDF vectorizer](https://scikit-learn.org/stable/modules/generated/sklearn.feature_extraction.text.TfidfVectorizer.html)
- [Scikit-learn Logistic Regression](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.LogisticRegression.html)
- [Flask deployment with Gunicorn](https://flask.palletsprojects.com/en/stable/deploying/gunicorn/)
