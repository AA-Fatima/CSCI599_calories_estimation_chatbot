# Meal detection data

`synthetic_meal_labels.csv` is **synthetic**: made by `python -m app.meals.synthetic`
(fixed seed 42) from Claude's assumptions about Lebanese meal times and foods, for 30
made-up users. Every row has `source = synthetic`.

It is a **pipeline check only, never a paper number**: the models are trained and tested
on patterns that were written into the generator (each meal mostly has its own foods), so
high scores say the code works, not that meal detection works for real people. Real
labels are the users' own choices and corrections, saved in the `meal_labels` table
(`source = user`); evaluate on them with `python -m app.meals.evaluate --no-synthetic`
once there are enough users.
