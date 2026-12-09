# Contributing to forest-walk

Thanks for helping! Bug reports, ideas and pull requests are all welcome.

## Report a bug or share an idea

Open an [issue](https://github.com/davidivab/forest-walk/issues/new/choose) and
pick a template. For drawing problems, a screenshot and the name of your
terminal and font help the most.

## Run it from source

forest-walk is a single file that uses only the Python standard library
(Python 3.12 or newer). No install is needed:

```sh
git clone https://github.com/davidivab/forest-walk
cd forest-walk
python3 forest_walk.py                  # default, small pixels
python3 forest_walk.py --normal         # bigger pixels
python3 forest_walk.py --demo-balloons  # sample Herdr balloons
```

## Run the tests

```sh
python3 -m unittest discover -s tests
```

The tests run without a terminal. They also run on GitHub for every pull
request, on Linux and macOS.

## Send a pull request

1. Fork the repository and create a branch for your change.
2. Keep the change focused: one fix or feature per pull request.
3. Add or update a test in `tests/` when you change how the game behaves.
4. Update the README and the `--help` text when you add or change a key or an
   option.
5. Keep it dependency-free: only the Python standard library.
6. Use [Conventional Commits](https://www.conventionalcommits.org/) for commit
   messages, for example `feat: add falling leaves in autumn`.

## Good first ideas

- New scenery: rivers, bridges, deer, falling leaves.
- Seasons or weather: rain, snow, fog.
- Performance: fewer CPU cycles per frame.
