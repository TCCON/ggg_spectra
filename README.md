# ggg_spectra

`ggg_spectra` plots spectrum files produced by GGG. It uses a local webserver to serve a [bokeh](https://bokeh.org/) app. It provides an interactive, browser-based interface for browsing spectra and saves a standalone HTML plot and a PNG each time you load one. You can also create the static HTML and PNG plot directly from a spectrum file without starting the interactive app.

![Screenshot of the ggg_spectra app](docs/images/app-screenshot.png)

## Requirements

- Python>=3.10

## Installation

`ggg_spectra` uses [pixi](https://pixi.sh) to manage its environment. [Install pixi](https://pixi.sh/latest/installation/), then clone the repository and install the environment:

```bash
git clone https://github.com/TCCON/ggg_spectra
cd ggg_spectra
pixi install --locked
```

This creates the default environment from `pixi.lock`, with Python, all dependencies, and an editable install of `ggg_spectra`, so changes to the code or line colors take effect without reinstalling. `--locked` installs the exact versions in `pixi.lock` and stops with an error if the lock file is out of date with `pyproject.toml`, instead of updating it. If you change the dependencies in `pyproject.toml`, run `pixi install` without `--locked` to update `pixi.lock`.

To run commands in the environment, prefix them with `pixi run`, for example:

```bash
pixi run ggg_spectra
```

or open a shell with the environment activated:

```bash
pixi shell
```

### Run the tests

```bash
pixi run test
```

To run the tests against every supported Python version (3.10 to 3.15):

```bash
pixi run test-all
```

### Lint and format

The code is checked with [ruff](https://docs.astral.sh/ruff/), with a 100-character line length and sorted imports:

```bash
pixi run lint
```

To fix import order and formatting automatically:

```bash
pixi run lint-fix
```

### Install with pip

If you do not use pixi, you can install the package into an existing Python environment with pip:

```bash
python -m pip install git+https://github.com/TCCON/ggg_spectra
```

This also provides the `ggg_spectra` command.

## Run the interactive app

Start the app with:

```bash
ggg_spectra
```

If you installed with pixi, run this inside `pixi shell`, or use `pixi run ggg_spectra` from the repository. The examples below follow the same rule.

By default, the app looks for spectra in the package's `spectra` directory. A browser window opens with a spectrum-selection menu and a field where you can enter a different source folder for spectra.

When you load a spectrum, the app also saves a standalone HTML plot in the current working directory. To stop the server, press `Ctrl+C` in the terminal where you started it.

## Command-line options

```text
ggg_spectra [-h] [-i INDIR] [-s SAVE_PATH] [--sizing-mode MODE] [-c COLORS]
```

| Option | Description |
| --- | --- |
| `-i`, `--indir` | Input spectra directory. You can also give the path to a single spectrum file to create a static plot. Defaults to the package's `spectra` directory. |
| `-s`, `--save-path` | Directory for saved HTML plots. Defaults to the current working directory. The directory must already exist. |
| `--sizing-mode` | Bokeh layout sizing mode. Defaults to `scale_both`. See `ggg_spectra --help` for the available choices. |
| `-c`, `--colors` | JSON file of species colors to use on top of the default colors. See [Customize line colors](#customize-line-colors). |
| `-h`, `--help` | Show command-line help. |

For example, to use another spectra folder and save plots to an existing output folder:

```bash
ggg_spectra --indir /path/to/spectra --save-path /path/to/output
```

You can also change the spectra folder from the app after it starts.

## Create a static plot

Pass a spectrum file to `--indir`. This creates an HTML plot and exits without starting the browser app:

```bash
ggg_spectra --indir /path/to/spectrum-file --save-path /path/to/output
```

The output filename is based on the spectrum filename. In the interactive app, you can enter a save extension to distinguish plots with the same spectrum filename; the extension is added after the spectrum name.

## Run directly

From the repository root, you can run the app without using the installed console command:

```bash
pixi run python -m ggg_spectra.main
```

To make a static plot this way:

```bash
pixi run python -m ggg_spectra.main --indir /path/to/spectrum-file --save-path /path/to/output
```

## Customize line colors

The default species colors are defined in `ggg_spectra/data/colors.json`. Species without a color are plotted in hot pink.

To change colors, write a JSON file that maps species names to colors and pass it with `--colors`. Use any color name or hex code that bokeh and matplotlib accept. For example, `my_colors.json`:

```json
{
    "co2": "#1f77b4",
    "newgas": "darkorange"
}
```

```bash
ggg_spectra --colors /path/to/my_colors.json
```

Colors in your file replace the default color for those species, and new species are added. All other species keep their default colors. This works for any installation, including a pip install from GitHub.

With an editable install (the pixi setup above or `pip install -e .`), you can also edit `ggg_spectra/data/colors.json` directly to change the defaults.

## Contact

For questions or issues, contact sebastien.roche@alumni.utoronto.ca.