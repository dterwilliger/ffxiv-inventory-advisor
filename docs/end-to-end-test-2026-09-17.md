# End-to-end test against the game's own crafting log (2026-09-17)

Refs #1, #4, #5. Question: does the pipeline (plugin dump, recipe index, advisor verdict) agree
with what the game itself shows for a real item in Daniel's bags?

## Method

1. Pick candidates using a recipe source that is not our datamining index: Garland Tools'
   `ingredient_of` for the item, then each result item's `craft` list for Recipe row ids.
2. Read the plugin's `completedRecipes` for those ids and the advisor's verdict.
3. Open the game's own Recipe Note at that recipe (the plugin has a file-triggered
   `open_recipe.txt` hook that calls `AgentRecipeNote.OpenRecipeByRecipeId`) and photograph the
   row. The orange checkmark on the recipe icon is the game's completion state, independent of
   anything the plugin reports. Screen capture via Desktop Duplication (dxcam).

## Results

| Item in bags | Consuming recipe (Garland) | Plugin says | Advisor verdict | Game's crafting log |
|---|---|---|---|---|
| Diremite Web x59 | Dew Thread, Weaver 23, recipe 547 | completed | SAFE (1 use, 1 done) | checkmark present |
| Mythrite Sand x2 | Mythrite Nugget, Blacksmith 51, recipe 2330 | not completed | OPEN | no checkmark |
| Ebony Log x4 | Ebony Lumber, Carpenter 50, recipe 30861 | not completed | OPEN | "No recipes to display" under Master Recipes (2) |
| Virgin Basilisk Egg x18 | Tinker's Calm, Alchemist 50, recipe 30935 | not completed | OPEN | "No recipes to display" under Master Recipes (2) |

The first two rows validate the pipeline in both directions. Three other one-recipe SAFE items
(Dodore Wing, Karakul Skin, Raptor Skin) have the same shape as Diremite Web and were not
photographed.

## What the test exposed

Two of the four OPEN recipes are behind a master recipe book (Master Carpenter II, Master
Alchemist II) that the character does not own, so the game cannot even display them. The
advisor currently counts them as plain OPEN. Follow-up: the plugin now dumps
`unlockedSecretRecipeBooks`, and the advisor should mark book-gated recipes separately so the
verdict reads "open, needs Master Alchemist II" rather than looking like an ordinary
uncrafted recipe. Decided the same evening: Daniel intends to collect every master book, so
book-gated recipes stay OPEN; the advisor only labels them.

## Notes for repeating this

- Keyboard input still does not reach the game; everything above was mouse clicks plus the
  file trigger. The game was closed with taskkill.
- Screenshots and crops are in the session scratchpad, not committed (they show the live UI).
