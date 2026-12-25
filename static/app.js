const form = document.querySelector("#task-form");

if (form) {
  const title = form.elements.title;
  const output = document.querySelector("#prediction");
  const preview = document.querySelector("#preview");
  const details = document.querySelector("#task-options");
  const deadline = form.elements.due_date;
  const noDeadline = form.elements.no_deadline;
  const suggested = new Map();
  const draftKey = "checdis-new-task-draft";
  let revision = 0;

  if (title.value === "") {
    try {
      title.value = localStorage.getItem(draftKey) || "";
    } catch {
      // Keep the task form available when storage is disabled.
    }
  }

  function clearSuggestions() {
    revision += 1;
    for (const [field, value] of suggested) {
      if (field.value === value) field.value = "";
    }
    suggested.clear();
    output.hidden = true;
  }

  title.addEventListener("input", () => {
    clearSuggestions();
    try {
      localStorage.setItem(draftKey, title.value);
    } catch {
      // Task creation still works when storage is disabled.
    }
  });

  if (noDeadline) {
    noDeadline.addEventListener("change", () => {
      deadline.disabled = noDeadline.checked;
    });
  }

  for (const field of [form.elements.category, form.elements.priority, deadline]) {
    field.addEventListener("change", () => suggested.delete(field));
  }

  form.addEventListener("submit", () => {
    try {
      localStorage.removeItem(draftKey);
    } catch {
      // A saved draft is optional.
    }
  });

  preview.hidden = false;
  preview.addEventListener("click", async () => {
    if (!title.reportValidity()) return;
    clearSuggestions();
    const requestRevision = revision;
    preview.disabled = true;
    output.textContent = "Analyzing task…";
    output.hidden = false;
    try {
      const response = await fetch(form.dataset.previewUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: title.value }),
      });
      const prediction = await response.json();
      if (requestRevision !== revision) return;
      if (!response.ok) throw new Error(prediction.error || "Analysis failed. Try again.");

      for (const name of ["category", "priority", "due_date"]) {
        const field = form.elements[name];
        if (!field.value && !field.disabled) {
          field.value = prediction[name];
          suggested.set(field, prediction[name]);
        }
      }
      details.open = true;
      output.textContent = [
        prediction.category,
        `${prediction.priority} priority`,
        `${prediction.deadline_label} · ${prediction.deadline_source}`,
      ].join("  /  ");
    } catch (error) {
      if (requestRevision === revision) {
        output.textContent = error instanceof SyntaxError ? "Analysis failed. Try again." : error.message;
      }
    } finally {
      preview.disabled = false;
    }
  });
}
