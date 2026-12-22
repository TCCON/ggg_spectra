import argparse
import json
import os
import re
from collections import OrderedDict

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
from bokeh.application import Application
from bokeh.application.handlers import FunctionHandler
from bokeh.embed import file_html
from bokeh.io import curdoc
from bokeh.io.state import curstate
from bokeh.layouts import Column, Row, gridplot
from bokeh.models import (
    Button,
    CheckboxGroup,
    CrosshairTool,
    CustomJS,
    Div,
    HoverTool,
    Legend,
    Range1d,
    Select,
    Span,
    TextInput,
)
from bokeh.plotting import figure
from bokeh.resources import CDN
from bokeh.server.server import Server
from jinja2 import Template
from tornado.ioloop import IOLoop

matplotlib.use("Agg")

SUBSCRIPT_DIGITS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")

DEFAULT_COLORS_PATH = os.path.join(
    os.path.abspath(os.path.dirname(__file__)), "data", "colors.json"
)

# Optional user colors file, set from the command line
colors_path = None


def load_colors(path=None):
    """
    Load the species colors.

    The bundled data/colors.json gives the default colors. If path is given,
    the colors in that file are added to the defaults, replacing the default
    color of any species it lists.
    """
    with open(DEFAULT_COLORS_PATH, "rb") as infile:
        colors = json.load(infile)

    if path is not None:
        with open(path, "rb") as infile:
            user_colors = json.load(infile)
        if not isinstance(user_colors, dict):
            raise ValueError(f"{path} must contain a JSON object mapping species names to colors")
        colors.update(user_colors)

    return colors


def pretty_species_name(name):
    if name.lower() in ["other", "solar"]:
        return name
    match = re.fullmatch(r"(\d*)(.*)", name)
    isotope_prefix, formula = match.groups()
    return isotope_prefix + formula.upper().translate(SUBSCRIPT_DIGITS)


def read_spt(path):
    """
    spt files are the spectrum files output by GFIT/GFIT2
    """

    DATA = {}

    with open(path, "r") as infile:
        content = infile.readlines()

    head = content[2].split()

    DATA["header"] = head

    content_T = np.array([[elem for elem in line.split()] for line in content[3:]], dtype=float).T

    DATA["columns"] = {}
    for var in head:
        DATA["columns"][var] = content_T[head.index(var)]

    DATA["params"] = content[1].split()
    DATA["sza"] = float(DATA["params"][4])
    DATA["zobs"] = float(DATA["params"][5])
    DATA["xzo"] = float(DATA["params"][10])

    # the % residuals, tm and tc are transmittances so we just need to multiply by 100 to get %
    if "Cont" in DATA["columns"].keys():
        cont = DATA["columns"]["Cont"]
        xzo = DATA["xzo"]
        DATA["columns"]["Tm"] = (DATA["columns"]["Tm"] / cont - xzo) / (1 - xzo)
        DATA["columns"]["Tc"] = (DATA["columns"]["Tc"] / cont - xzo) / (1 - xzo)
    resid = 100.0 * (DATA["columns"]["Tm"] - DATA["columns"]["Tc"])
    rms_resid = np.sqrt(np.mean(np.square(resid)))  # rms of residuals

    DATA["resid"] = resid
    DATA["rms_resid"] = rms_resid

    return DATA


def save_matplotlib_plot(
    spectrum,
    header,
    columns,
    residuals,
    rms_resid,
    sza,
    zobs,
    colors,
    html_path,
):
    """Save a Matplotlib version of the spectrum and residual plots."""
    freq = columns["Freq"]
    not_gas = 4 if "Cont" in header else 3

    fig, (ax_spec, ax_resid) = plt.subplots(
        2,
        1,
        sharex=True,
        figsize=(12, 6),
        gridspec_kw={"height_ratios": [4, 1]},
    )

    for species_name in header[not_gas:]:
        ax_spec.plot(
            freq,
            columns[species_name],
            color=colors.get(species_name, "hotpink"),
            linewidth=2,
            label=pretty_species_name(species_name),
        )

    ax_spec.plot(
        freq,
        columns["Tm"],
        color="black",
        linewidth=2,
        label="Measured",
    )
    ax_spec.plot(
        freq,
        columns["Tc"],
        color="chartreuse",
        linewidth=2,
        label="Calculated",
    )

    ax_spec.set_title(
        f"{spectrum}; SZA={sza}; zobs={zobs}km; "
        f"%resid=100*(Measured-Calculated); RMSresid={rms_resid:.4f}%"
    )
    ax_spec.set_ylabel("Transmittance")
    ax_spec.set_ylim(-0.04, 1.04)

    ax_resid.plot(freq, residuals, color="black")
    ax_resid.axhline(0, color="red")
    ax_resid.set_xlabel("Wavenumber (cm$^{-1}$)")
    ax_resid.set_ylabel("% Residuals")
    ax_resid.set_ylim(-3, 3)

    for ax in (ax_spec, ax_resid):
        ax.tick_params(labelsize=13)
        ax.yaxis.label.set_size(14)
        ax.xaxis.label.set_size(14)

    ax_spec.legend(
        loc="upper left",
        bbox_to_anchor=(1.02, 1),
        frameon=False,
    )

    fig.subplots_adjust(right=0.80, hspace=0.08)

    png_path = os.path.splitext(html_path)[0] + ".png"
    try:
        fig.savefig(png_path, dpi=150, bbox_inches="tight")
    finally:
        plt.close(fig)

    print(f"Wrote {png_path}")


def save_x_bounds(attr, old, new):
    global spt_data
    if attr == "start":
        spt_data["fig_x"][0] = new
    else:
        spt_data["fig_x"][1] = new


def save_y_bounds(attr, old, new):
    global spt_data
    if attr == "start":
        spt_data["fig_y"][0] = new
    else:
        spt_data["fig_y"][1] = new


def save_y_resid_bounds(attr, old, new):
    global spt_data
    if attr == "start":
        spt_data["fig_resid_y"][0] = new
    else:
        spt_data["fig_resid_y"][1] = new


def update_bounds():
    """
    When loading a new spectrum, keep the same axis limits that were last used with the previous
    spectrum.
    """
    global spt_data

    if "prev_spec" not in spt_data.keys():
        return
    cur_spec = spt_data["cur_spec"]

    fig = curdoc().select_one({"name": "spec_fig"})
    fig_resid = curdoc().select_one({"name": "resid_fig"})

    cur_x = spt_data[cur_spec]["columns"]["Freq"]
    prev_x = spt_data["fig_x"]

    # window half-width, will allow to keep zooms that slightly exceed the window wavenumber range
    cur_xhw = (cur_x[-1] - cur_x[0]) / 2.0

    # only update horizontal bounds if they fit in the new spectrum data
    if cur_x[0] - cur_xhw < prev_x[0] and cur_x[-1] + cur_xhw > prev_x[1]:
        fig.x_range.start, fig.x_range.end = spt_data["fig_x"]

    # since it is all transmittance we can always update the vertical bounds
    fig.y_range.start, fig.y_range.end = spt_data["fig_y"]
    fig_resid.y_range.start, fig_resid.y_range.end = spt_data["fig_resid_y"]


def load_spectrum():
    """
    Callback for the load_spectrum button
    """

    global spt_data

    spectrum = curdoc().select_one({"name": "select_spectrum"}).value
    if spectrum == "":
        return

    cur_path = curdoc().select_one({"name": "path_input"}).value

    auto_save_checkbox = curdoc().select_one({"name": "auto_save"})
    spt_data["auto_save"] = 0 in auto_save_checkbox.active

    # read the spectrum file
    spt_data[spectrum] = read_spt(os.path.join(cur_path, spectrum))

    spt_data["cur_spec"] = spectrum

    doc_maker()

    update_bounds()

    spt_data["prev_spec"] = spectrum


def update_spec_path(attr, old, new):
    """
    Changes the path to the spectra
    """
    global spec_path

    spec_path = new

    select_spectrum = curdoc().select_one({"name": "select_spectrum"})
    path_input = curdoc().select_one({"name": "path_input"})

    if not os.path.isdir(spec_path):
        print("The given path is not an existing directory\nReverting to previous spectrum folder")
        path_input.value = old
    else:
        select_spectrum.options = [""] + sorted(os.listdir(spec_path))


def add_vlinked_crosshairs(fig1, fig2):
    """
    Make a crosshair to follow the mouse
    """
    cross = Span(dimension="height")
    cross1 = CrosshairTool(dimensions="height", overlay=cross)
    cross2 = CrosshairTool(dimensions="height", overlay=cross)
    fig1.add_tools(cross1)
    fig2.add_tools(cross2)


def update_save_input(attr, old, new):
    """
    Save the value of the save_input widget in spt_data so it can be preserved after a new call to
    doc_maker
    """
    global spt_data

    spt_data["save_ext"] = new


def build_figure(
    spec_path: str,
    save_path: str = os.getcwd(),
    sizing_mode: str = "scale_both",
    save_files: bool = True,
    colors_path: str | None = None,
):
    """
    Make the figure
    """
    global spt_data

    TOOLS = "box_zoom,wheel_zoom,pan,undo,redo,reset,crosshair,save"  # tools for bokeh figures

    # The default color of each element is in ggg_spectra/data/colors.json
    # this should include all the standard tccon species
    # it is ok for different species to have the same color if they are not retrieved in the same
    # window
    # colors_path can point to a user file that adds or overrides colors
    colors = load_colors(colors_path)

    static = os.path.isfile(spec_path)

    if static:
        spt_data = {}
        spt_data["cur_spec"] = os.path.basename(spec_path)
        spt_data["save_ext"] = ""
        spt_data[os.path.basename(spec_path)] = read_spt(spec_path)

    spectrum = spt_data["cur_spec"]

    # extension for the saved file name based on the path to spectra
    ext = spt_data["save_ext"]

    if ext:
        save_file = os.path.join(save_path, "{}_{}.html".format(spectrum, ext))
    else:
        save_file = os.path.join(save_path, "{}.html".format(spectrum))

    header = spt_data[spectrum]["header"]

    species = np.array([spt_data[spectrum]["columns"][var] for var in header])
    SZA = str(spt_data[spectrum]["sza"])
    zobs = str(spt_data[spectrum]["zobs"])

    freq = spt_data[spectrum]["columns"]["Freq"]  # the frequency list
    tm = spt_data[spectrum]["columns"]["Tm"]  # measured transmittance list
    tc = spt_data[spectrum]["columns"]["Tc"]  # calculated transmittance list
    if "Cont" in header:
        not_gas = 4
    else:
        not_gas = 3  # number of column that are not retrieved species
    residuals = spt_data[spectrum]["resid"]  # 100*(calculated - measured)
    sigma_rms = spt_data[spectrum]["rms_resid"]  # sqrt(mean(residuals**2))

    # spectrum figure
    fig = figure(
        name="spec_fig",
        title=spectrum
        + "; SZA="
        + SZA
        + "; zobs="
        + zobs
        + "km; %resid=100*(Measured-Calculated); RMSresid="
        + ("%.4f" % sigma_rms)
        + "%",
        width=1000,
        height=400,
        tools=TOOLS,
        y_range=Range1d(-0.04, 1.04),
        outline_line_alpha=0,
        active_inspect="crosshair",
        active_drag="box_zoom",
        sizing_mode=sizing_mode,
    )
    # residual figure
    fig_resid = figure(
        name="resid_fig",
        width=1000,
        height=150,
        x_range=fig.x_range,
        tools=TOOLS,
        y_range=Range1d(-3, 3),
        outline_line_alpha=0,
        active_inspect="crosshair",
        active_drag="box_zoom",
        sizing_mode=sizing_mode,
    )

    # axes labels
    fig_resid.xaxis.axis_label = "Wavenumber (cm\u207b\u00b9)"
    fig_resid.yaxis.axis_label = "% Residuals"

    fig.yaxis.axis_label = "Transmittance"

    for elem in [fig, fig_resid]:
        elem.yaxis.axis_label_text_font_size = "14pt"
        elem.yaxis.major_label_text_font_size = "13pt"

        elem.xaxis.axis_label_text_font_size = "14pt"
        elem.xaxis.major_label_text_font_size = "13pt"

    N_plots = list(
        range(len(species) - not_gas + 2)
    )  # a range list from 0 to the number of plots, used by the checkbox group

    # group of checkboxes that will be used to toggle line and HoverTool visibility
    checkbox = CheckboxGroup(
        labels=header[not_gas:] + ["Measured", "Calculated"], active=N_plots, width=200
    )

    # plotting species lines
    plots = []
    for j in range(len(species) - not_gas):
        species_name = header[j + not_gas]
        display_name = pretty_species_name(species_name)
        if species_name not in colors.keys():
            colo = "hotpink"
            print(
                '/!\\ header[j+not_gas] not in the "colors" dictionary, using hotpink by default; '
                "update the colors dictionary to use a specific color !"
            )
        else:
            colo = colors[species_name]

        plots.append(
            fig.line(
                x=freq,
                y=species[j + not_gas],
                color=colo,
                line_width=2,
                name=display_name,
            )
        )
        # each line has a associated hovertool with a callback that
        # looks at the checkboxes status for the tool visibility.
        fig.add_tools(
            HoverTool(
                mode="vline",
                line_policy="prev",
                renderers=[plots[j]],
                tooltips=OrderedDict(
                    [
                        ("name", display_name),
                        ("index", "$index"),
                        ("(x;y)", "(@x{0.00} ; @y{0.000})"),
                    ]
                ),
            )
        )

    # adding the measured spectrum
    plots.append(fig.line(x=freq, y=tm, color="black", line_width=2, name="Tm"))
    fig.add_tools(
        HoverTool(
            mode="vline",
            line_policy="prev",
            renderers=[plots[j + 1]],
            tooltips=OrderedDict(
                [("name", "Measured"), ("index", "$index"), ("(x;y)", "(@x{0.00} ; @y{0.000})")]
            ),
        )
    )

    # adding the calculated spectrum
    plots.append(fig.line(x=freq, y=tc, color="chartreuse", line_width=2, name="Tc"))

    # legend outside of the figure
    fig_legend = Legend(
        items=[
            (pretty_species_name(header[j + not_gas]), [plots[j]])
            for j in range(len(species) - not_gas)
        ]
        + [("Measured", [plots[-2]]), ("Calculated", [plots[-1]])],
        location=(0, 0),
        border_line_alpha=0,
    )
    fig.add_layout(fig_legend, "right")
    fig.legend.click_policy = "hide"
    fig.legend.inactive_fill_alpha = 0.6

    # now the residual figure
    resid_plot = fig_resid.line(x=freq, y=residuals, color="black", name="residuals")
    fig_resid.line(x=freq, y=np.zeros(len(freq)), color="red")
    fig_resid.add_tools(
        HoverTool(
            mode="vline",
            line_policy="prev",
            renderers=[resid_plot],
            tooltips={"index": "$index", "(x;y)": "($x{0.00} ; $y{0.000})"},
        )
    )

    # set up a dummy legend for the residual figure so that it aligns with the spectrum figure
    dummy = fig_resid.line(
        x=freq, y=[0 for i in range(len(freq))], color="white", visible=False, alpha=0
    )
    fig_resid_legend = Legend(
        items=[("               ", [dummy])], location=(0, 0), border_line_alpha=0
    )
    fig_resid.add_layout(fig_resid_legend, "right")

    # checkbox group callback
    checkbox_iterable = [("p" + str(i), plots[i]) for i in N_plots] + [("checkbox", checkbox)]
    checkbox_code = "".join(
        ["p" + str(i) + ".visible = checkbox.active.includes(" + str(i) + ");" for i in N_plots]
    )
    checkbox.js_on_change(
        "active",
        CustomJS(args={key: value for key, value in checkbox_iterable}, code=checkbox_code),
    )

    # button to uncheck all checkboxes
    clear_button = Button(label="Hide all lines", width=200)
    clear_button_code = """checkbox.active=[];""" + checkbox_code
    clear_button.js_on_click(
        CustomJS(args={key: value for key, value in checkbox_iterable}, code=clear_button_code)
    )

    # button to check all checkboxes
    check_button = Button(label="Show all lines", width=200)
    check_button_code = """checkbox.active=""" + str(N_plots) + """;""" + checkbox_code
    check_button.js_on_click(
        CustomJS(args={key: value for key, value in checkbox_iterable}, code=check_button_code)
    )

    # title div
    div = Div(
        text='<p align="center"><font size=4><b>{}</b></font></p>'.format(ext),
        width=200,
    )

    add_vlinked_crosshairs(fig, fig_resid)

    sub_grid = gridplot(
        [[fig], [fig_resid]],
        toolbar_location="left",
        sizing_mode=sizing_mode,
    )

    # put all the widgets in a box
    group = Column(clear_button, check_button, div, width=200, name="group")

    # the final grid for static plots
    grid = Row(
        sub_grid,
        group,
        sizing_mode=sizing_mode,
    )

    if save_files:
        # save a standalone html document in ggg_spectra/save
        with open(save_file, "w") as outfile:
            outfile.write(
                file_html(
                    grid,
                    CDN,
                    spectrum[:12] + spectrum[-3:],
                    _always_new=True,
                )
            )
        print(f"Wrote {save_file}")

        # also save a png
        save_matplotlib_plot(
            spectrum=spectrum,
            header=header,
            columns=spt_data[spectrum]["columns"],
            residuals=residuals,
            rms_resid=sigma_rms,
            sza=SZA,
            zobs=zobs,
            colors=colors,
            html_path=save_file,
        )

    if not static:
        return clear_button, check_button, sub_grid, fig, fig_resid


def doc_maker():
    """
    Build the document layout
    """

    global spt_data

    curdoc().clear()  # removes everything in the current document

    # Setup the widgets with python callbacks

    # dropdown to select a spectrum
    select_spectrum = Select(
        title="Select a spectrum:",
        value="",
        options=[""] + os.listdir(spec_path),
        name="select_spectrum",
        width=200,
    )

    # textinput to give the full path to the location of spectra
    path_input = TextInput(title="Spectra folder", width=200, name="path_input")
    path_input.on_change("value", update_spec_path)

    # textinput to change the extension for the save spectra spectrum_extension.html
    save_input = TextInput(title="Save ext (spectrum_ext.html)", width=200, name="save_input")
    save_input.on_change("value", update_save_input)

    # button to load the spectrum selected in the 'select_spectrum' dropdown
    load_button = Button(label="Load spectrum", width=200, css_classes=["custom_button"])
    load_button.on_click(load_spectrum)

    # checkbox to toggle saving static html and png files ON/OFF
    auto_save_checkbox = CheckboxGroup(
        labels=["Auto-save plots (HTML and PNG)"],
        active=[0] if spt_data.get("auto_save", True) else [],
        name="auto_save",
        width=200,
    )

    if spt_data == {}:
        curdoc().add_root(
            Column(
                path_input,
                select_spectrum,
                save_input,
                load_button,
                auto_save_checkbox,
            )
        )
        save_input.value = ""
        spt_data["save_ext"] = ""
        if spec_path:
            path_input.value = spec_path
        else:
            path_input.value = spec_path
        return

    save_input.value = spt_data["save_ext"]

    # build the static widgets and save the static html figure
    (
        clear_button,
        check_button,
        sub_grid,
        fig,
        fig_resid,
    ) = build_figure(
        spec_path,
        save_path,
        sizing_mode,
        save_files=spt_data.get("auto_save", True),
        colors_path=colors_path,
    )

    group = Column(
        clear_button,
        check_button,
        path_input,
        select_spectrum,
        save_input,
        load_button,
        auto_save_checkbox,
        width=200,
    )

    app_grid = Row(
        sub_grid,
        group,
        sizing_mode=sizing_mode,
    )

    # Callbacks on axis ranges of figures, do this after the doc was saved as standalone html
    if "fig_x" not in spt_data.keys():
        spt_data.update(
            {
                "fig_x": [fig.x_range.start, fig.x_range.end],
                "fig_y": [fig.y_range.start, fig.y_range.end],
                "fig_resid_y": [fig_resid.y_range.start, fig_resid.y_range.end],
            }
        )
    fig.x_range.on_change("start", save_x_bounds)
    fig.x_range.on_change("end", save_x_bounds)
    fig.y_range.on_change("start", save_y_bounds)
    fig.y_range.on_change("end", save_y_bounds)
    fig_resid.y_range.on_change("start", save_y_resid_bounds)
    fig_resid.y_range.on_change("end", save_y_resid_bounds)

    # add that grid to the document
    curdoc().add_root(app_grid)

    if spec_path:
        path_input.value = spec_path
    else:
        path_input.value = spec_path


def modify_doc(doc):
    global spt_data
    spt_data = {}

    doc.template = Template(
        """
    {% extends base %}
    {% block preamble %}
    <style>
      html, body {
        width: 100%;
        height: 100%;
        margin: 0;
        padding: 0;
      }
      .bk-root {
        width: 100vw;
        height: 100vh;
      }
    </style>
    {% endblock %}
    """
    )

    curstate().document = doc
    doc.title = "TCCON"
    doc_maker()


def start_server():
    """
    Start the bokeh server and connect to it.
    """
    print("Preparing a bokeh application.")
    io_loop = IOLoop.current()
    bokeh_app = Application(FunctionHandler(modify_doc))

    server = Server({"/": bokeh_app}, io_loop=io_loop)
    server.start()
    if server.address is None:
        address = f"localhost:{server.port}"
    else:
        address = server.address

    print(f"Opening Bokeh application at {address}")

    io_loop.add_callback(server.show, "/")
    io_loop.start()


def main():
    global save_path, spec_path, sizing_mode, colors_path

    app_path = os.path.abspath(os.path.dirname(__file__))
    spec_path = os.path.join(app_path, "spectra")

    parser = argparse.ArgumentParser(
        description="Plot the contents of spectrum files created by GGG using a bokeh server"
    )
    parser.add_argument(
        "-i",
        "--indir",
        default=spec_path,
        help=(
            "full path to the directory where GGG spectra are saved. If a full path to a spectrum "
            "file is given instead, only save a static html plot for that file"
        ),
    )
    parser.add_argument(
        "-s",
        "--save-path",
        default=os.getcwd(),
        help=(
            "full path to the directory where the html plots will be saved, defaults to the "
            "current working directory"
        ),
    )
    parser.add_argument(
        "--sizing-mode",
        default="scale_both",
        choices=[
            "fixed",
            "scale_width",
            "scale_height",
            "scale_both",
            "stretch_width",
            "stretch_height",
            "stretch_both",
        ],
        help="Bokeh sizing mode (default: scale_both)",
    )
    parser.add_argument(
        "-c",
        "--colors",
        default=None,
        help=(
            "full path to a JSON file mapping species names to colors. Its colors are added to "
            "the default colors, replacing the default color of any species it lists"
        ),
    )

    args = parser.parse_args()

    spec_path = args.indir
    save_path = args.save_path
    sizing_mode = args.sizing_mode
    colors_path = args.colors

    if colors_path is not None:
        try:
            load_colors(colors_path)
        except (OSError, ValueError) as err:
            parser.error(f"could not read the colors file {colors_path}: {err}")

    if not os.path.exists(spec_path):
        # not need to raise an exception since it can still be updated in the input widget
        print(
            f"You gave a wrong path: {spec_path}\n"
            "Update the spectrum path using the TextInput widget"
        )

    print(f"Each open spectrum will be saved as a standalone html file under {save_path}")

    if os.path.isfile(spec_path):
        build_figure(spec_path, save_path, sizing_mode, colors_path=colors_path)
    else:
        start_server()


if __name__ == "__main__":
    main()
