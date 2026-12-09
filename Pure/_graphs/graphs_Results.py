import json
import os
from collections import Counter

import matplotlib.pyplot as plt
import seaborn as sns

# Config

sns.set_theme(style="whitegrid", context="notebook", palette="Set2")

plt.rcParams.update({
    "figure.figsize": (9, 7),
    "figure.dpi": 120,
    "font.family": "DejaVu Sans",
    "font.size": 11,
    "axes.titlesize": 15,
    "axes.titleweight": "bold",
})

COLORS = {
    "correct": "#6dca06",
    "incorrect": "#f94d4d",
    "error": "#f4a671",
}

ERROR_COLOR_PALETTE = "Set3"

OUTPUT_FOLDER = "charts"


# LOADING AND PROCESSING

def load_results(file_path):
    with open(file_path, "r", encoding="utf-8") as file:
        return json.load(file)


def get_statistics(results):
    correct = 0
    incorrect = 0
    errors = Counter()

    for result in results:

        if "error" in result:
            error_type = result["error"].get("exception_type", "Nieznany błąd")
            errors[error_type] += 1

        elif result.get("is_correct") is True:
            correct += 1

        elif result.get("is_correct") is False:
            if result.get("generated_answer") is None:
                errors["null"] += 1
            else:
                incorrect += 1

    return correct, incorrect, errors


def set_chart_titles(title, subtitle):
    plt.suptitle(title, fontsize=16, fontweight="bold", y=0.98)

    plt.title(
        subtitle,
        fontsize=11,
        color="gray",
        pad=15
    )


def save_chart(filename):
    plt.tight_layout(rect=[0, 0.05, 1, 0.92])
    plt.savefig(os.path.join(OUTPUT_FOLDER, filename), dpi=300, bbox_inches="tight")
    plt.close()


# 1. CORRECTNESS PIE CHART (WITHOUT ERRORS)

def plot_correctness(correct, incorrect, subtitle, filename):

    labels = ["Poprawne odpowiedzi", "Niepoprawne odpowiedzi"]
    values = [correct, incorrect]

    colors = [
        COLORS["correct"],
        COLORS["incorrect"]
    ]

    plt.figure()

    plt.pie(
        values,
        labels=None,
        colors=colors,
        autopct=lambda p: f"{p:.1f}%" if p > 0 else "",
        startangle=90,
        pctdistance=0.65,
        wedgeprops={"edgecolor": "white", "linewidth": 2},
        textprops={"fontsize": 12}
    )

    set_chart_titles("Poprawność odpowiedzi", subtitle)

    plt.legend(
        labels,
        title="Wyniki",
        loc="lower center",
        bbox_to_anchor=(0.5, -0.12),
        ncol=2
    )

    save_chart(filename)


# 2. CORRECTNESS PIE CHART (DISTINCT ERRORS)

def plot_correctness_with_errors(correct, incorrect, errors, subtitle, filename):

    error_count = sum(errors.values())

    labels = [
        "Poprawne odpowiedzi",
        "Niepoprawne odpowiedzi",
        "Błędy"
    ]

    values = [
        correct,
        incorrect,
        error_count
    ]

    colors = [
        COLORS["correct"],
        COLORS["incorrect"],
        COLORS["error"]
    ]

    plt.figure()

    plt.pie(
        values,
        labels=None,
        colors=colors,
        autopct=lambda p: f"{p:.1f}%" if p > 0 else "",
        startangle=90,
        pctdistance=0.65,
        wedgeprops={"edgecolor": "white", "linewidth": 2},
        textprops={"fontsize": 12}
    )

    set_chart_titles("Rozkład wyników przetwarzania", subtitle)

    plt.legend(
        labels,
        title="Kategorie",
        loc="lower center",
        bbox_to_anchor=(0.5, -0.12),
        ncol=3
    )

    save_chart(filename)


# 3. ERROR TYPES PIE CHART

def plot_error_distribution(errors, subtitle, filename):

    if not errors:
        print("Brak błędów do przedstawienia na wykresie.")
        return

    labels = list(errors.keys())
    values = list(errors.values())

    colors = sns.color_palette(ERROR_COLOR_PALETTE, n_colors=len(labels))

    plt.figure()

    plt.pie(
        values,
        labels=None,
        colors=colors,
        autopct=lambda p: f"{p:.1f}%" if p > 0 else "",
        startangle=90,
        pctdistance=0.65,
        wedgeprops={"edgecolor": "white", "linewidth": 2},
        textprops={"fontsize": 12}
    )

    set_chart_titles("Struktura występujących błędów", subtitle)

    plt.legend(
        labels,
        title="Rodzaj błędu",
        loc="lower center",
        bbox_to_anchor=(0.5, -0.12),
        ncol=2
    )

    save_chart(filename)


# MAIN

if __name__ == "__main__":

    os.makedirs(OUTPUT_FOLDER, exist_ok=True)

    MODEL_NAME = "Llama"
    SYSTEM_VERSION = "3.1-8B"
    DATABASE = "AQUARAT"

    FILES = [
        "results/model1.json",
        "results/model2.json",
        "results/model3.json",
    ]

    subtitle = f"Model: {MODEL_NAME} | Wersja systemu: {SYSTEM_VERSION} | Baza pytań: {DATABASE}"
    filename_prefix = f"{MODEL_NAME}_{SYSTEM_VERSION}_{DATABASE}".replace(" ", "_")

    for file_path in FILES:

        results = load_results(file_path)
        correct, incorrect, errors = get_statistics(results)

        file_name = os.path.splitext(os.path.basename(file_path))[0]

        plot_correctness(correct, incorrect, subtitle,f"{filename_prefix}_poprawnosc.png")
        plot_correctness_with_errors(correct, incorrect, errors, subtitle,f"{filename_prefix}_{file_name}_rozkladWynikow.png")
        plot_error_distribution(errors, subtitle,f"{filename_prefix}_{file_name}_typyBledow.png")
