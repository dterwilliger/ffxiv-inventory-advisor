# Roadmap (written 2026-12-26)

The tool answers "what should I do with this?" for anything you own, with the reason. It never
touches items in the game.

## The three goals, in order

1. Finish the level-by-level crafting log. Master and special recipes count only as steps towards a
   level recipe, and every master book is assumed owned.
2. Free inventory space, never at the cost of goal 1.
3. Process single-purpose materials into their product instead of selling them.

## What works today

- The plugin saves what you own and have crafted; **Refresh** writes hover lines, and the window shows
  each place's free and safe slots, with **Keep** and **Stop keeping** buttons.
- `cleanup` and `plan` for materials, `bagmess` and `coffers` for gear, `batch` and `ventures` for new
  recipes, `market` for prices and what to list next, `shops` for who sells an item.
- One keep decision behind the advice: gear `bagmess` keeps, and the items, kinds and amounts in
  `keep.json`.

## The plan

Fix the advice already given, most useful first. `python tools/plan_counts.py` measures each.

1. Follow the player's rules everywhere: nothing kept is offered for sale (done).
2. An answer when you hover any item (done).
3. Show the price to ask instead of the cheapest listing (done).
4. Show places with their free and safe slots, and warn before the bags fill (done).
5. Make Refresh and Keep finish within 2.5 seconds (done; in the game on a busy PC they take up to 7).

Ideas nobody asked for: every path out of an item, unlock goals such as hairstyles and titles,
activity stances, and a model for unclear items.
