"""Plot comparable window distributions or separate, direction-specific traces."""
import argparse
import hashlib
import tempfile
from collections import defaultdict
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from common import (ensure_output_safe, finite_number, known_identity, measurement_signature, read_json,
                    select_windows, sha256, source_paths, validate_windows, write_json)
from investigation_io import snapshot_json
from report_design import ASSETS, load_theme
from plot_style import context, entity_styles, wrap, labels, publish_figures


def ecdf_points(values, weights):
    """Include the zero-to-one jump even for a constant/singleton population."""
    values, inverse = np.unique(np.asarray(values), return_inverse=True)
    mass = np.zeros(len(values))
    np.add.at(mass, inverse, weights)
    cumulative = np.cumsum(mass) / mass.sum()
    return np.r_[values[0], values], np.r_[0., cumulative]


def plot(windows, output_dir, mode='distribution', min_coverage=.8, protected_paths=(), theme_path=None,
         language='en', plot_labels=None, threshold=None, *, window_source=None):
    root = Path(output_dir).absolute()
    windows = validate_windows(windows)
    protected = (list(protected_paths) + source_paths({'windows': windows})
                 + [ASSETS/'theme.json'] + ([theme_path] if theme_path else []))
    ensure_output_safe(root/'figures.json', protected, '.json')
    if root.exists() or root.is_symlink():
        raise ValueError('Use a fresh plot output directory; existing figures are never overwritten')
    root = root.parent.resolve() / root.name
    theme = load_theme(theme_path)
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.wireless-plots-', dir=root.parent) as temporary, context(theme):
        staging = Path(temporary)
        artifacts = _plot(windows, staging, mode, min_coverage, theme, labels(language, plot_labels), threshold)
        for figure in artifacts:
            png = Path(figure['path'])
            svg = png.with_suffix('.svg')
            for path in (png, svg):
                ensure_output_safe(root/path.name, protected)
            figure['path'] = str(root/png.name)
            if window_source is not None:
                figure['sha256'] = sha256(png)
                figure['svg'] = {'path': str(root/svg.name), 'sha256': sha256(svg)}
                figure['source'] = window_source
        if window_source is not None:
            write_json(staging/'figures.json', artifacts, protected)
            if sha256(window_source['path']) != window_source['sha256']:
                raise ValueError('Normalized windows changed while plotting; no figures were published')
        publish_figures(staging, root)
    return artifacts


def _plot(windows, root, mode, min_coverage, theme, label, threshold):
    min_coverage = finite_number(min_coverage, 'min_coverage', positive=True)
    if min_coverage > 1 or mode not in {'distribution', 'timeline'}:
        raise ValueError('Invalid coverage or plot mode')
    if threshold is not None:
        if mode != 'timeline':
            raise ValueError('A threshold line requires timeline mode')
        threshold = finite_number(threshold, 'threshold')
    styles = entity_styles([r['entity'] for r in windows], theme)
    def valid(row):
        return row['value'] is not None and row['coverage'] >= min_coverage
    if not any(valid(r) for r in windows):
        raise ValueError('No valid windows to plot')
    families = defaultdict(list)
    for row in windows:
        families[(row['direction'], row['condition'], row['metric'], row['unit'])].append(row)
    plans = []
    for key, rows in families.items():
        if len({measurement_signature(r) for r in rows}) != 1:
            raise ValueError('Incompatible measurement contracts in a plot family')
        if not any(valid(r) for r in rows):
            continue
        runs = defaultdict(list)
        for row in rows:
            runs[(row['entity'], row['run_id'])].append(row)
        name = hashlib.sha256(repr((key, mode)).encode()).hexdigest()[:12]
        count = len({entity for entity, run in runs}) if mode == 'distribution' else len(runs)
        per_page = theme['plot_series_per_panel'] if mode == 'distribution' else theme['plot_rows_per_page']
        if mode == 'distribution':
            longest = max(len(wrap(entity+' ('+label['runs']+'=999)', 36).splitlines()) for entity, run in runs)
            per_page = min(per_page, max(1, 6//longest))
        names = [f'{name}_{i + 1}' for i in range((count + per_page - 1) // per_page)]
        plans.append((key, rows, runs, names, per_page))
    artifacts = []
    for key, rows, runs, names, per_page in plans:
        direction, condition, metric, unit = key
        parts = []
        if mode == 'distribution':
            entities = defaultdict(dict)
            for (entity, run), rr in runs.items():
                good = [r for r in rr if valid(r)]
                if good:
                    entities[entity][run] = good
            items = sorted(entities.items())
            all_values = [r['value'] for r in rows if valid(r)]
            low, high = min(all_values), max(all_values)
            pad = max((high-low)*.05, abs(high)*.01, .01)
            for page in range(0, len(items), per_page):
                fig, ax = plt.subplots(figsize=(theme['plot_width_in'], 5.4))
                subset = items[page:page+per_page]
                for entity, groups in subset:
                    values, weights = [], []
                    for group in groups.values():
                        w = np.array([(r['end_s'] - r['start_s']) * r['coverage'] for r in group])
                        values.extend(r['value'] for r in group)
                        weights.extend(w / w.sum() / len(groups))
                    x, y = ecdf_points(values, weights)
                    ax.step(x, y, where='post', linewidth=1.8, marker='.' if len(x) <= 3 else None,
                            label=wrap(f'{entity} ({label["runs"]}={len(groups)})', 36), **styles[entity])
                ax.set_xlabel(wrap(f'{metric} ({unit})'))
                ax.set_ylabel(wrap(label['ecdf'], 36))
                ax.set_xlim(low-pad, high+pad)
                ax.set_ylim(0, 1.02)
                handles, legend_labels = ax.get_legend_handles_labels()
                legend = fig.legend(handles, legend_labels, loc='lower center', bbox_to_anchor=(.5, .015), ncol=2, frameon=False)
                fig.canvas.draw()
                fig._whitepaper_bottom = legend.get_window_extent(fig.canvas.get_renderer()).y1/fig.bbox.height+.09
                parts.append((fig, names[page//per_page], [entity for entity, groups in subset],
                              sorted(run for _, groups in subset for run in groups)))
        else:
            items = sorted(runs.items())
            all_values = [r['value'] for r in rows if valid(r)]
            if threshold is not None:
                all_values.append(threshold)
            low, high = min(all_values), max(all_values)
            pad = max((high - low) * .05, abs(high) * .01, .01)
            per_page = theme['plot_rows_per_page']
            for page in range(0, len(items), per_page):
                subset = items[page:page + per_page]
                fig, axes = plt.subplots(len(subset), 1, figsize=(theme['plot_width_in'], 2.5 * len(subset)+.5), squeeze=False)
                for ax, ((entity, run), rr) in zip(axes.flat, subset):
                    ordered = sorted(rr, key=lambda r: r['start_s'])
                    for row in ordered:
                        if valid(row):
                            ax.plot([row['start_s'], row['end_s']], [row['value'], row['value']], linewidth=1.8, **styles[entity])
                    if threshold is not None:
                        ax.axhline(threshold, color=theme['muted_color'], linestyle='--', linewidth=1)
                    ax.set_title(wrap(run if entity == run else f'{entity} / {run}'), loc='left')
                    ax.set_xlim(ordered[0]['start_s'], ordered[-1]['end_s'])
                    ax.set_ylim(low - pad, high + pad)
                    ax.set_ylabel(f'{metric}\n({unit})')
                    ax.set_xlabel(wrap(label['time']))
                parts.append((fig, names[page // per_page], [entity for (entity, run), rows in subset],
                              [run for (entity, run), rows in subset]))
        for fig, name, included_entities, included_runs in parts:
            try:
                title_parts = [value for value in (direction, condition) if known_identity(value)] + [metric]
                fig.suptitle(wrap(' | '.join(title_parts)), fontsize=theme['plot_font_pt']+1)
                for ax in fig.axes:
                    ax.grid(alpha=.2)
                fig.tight_layout(rect=(0, getattr(fig, '_whitepaper_bottom', 0), 1, .93))
                fig.savefig(root / (name + '.png'), dpi=220)
                fig.savefig(root / (name + '.svg'))
            finally:
                plt.close(fig)
            png = (root / (name + '.png')).resolve()
            artifacts.append({'id': name, 'path': str(png), 'direction': direction,
                              'condition': condition, 'metric': metric, 'unit': unit, 'mode': mode,
                              'measurement_signature': list(measurement_signature(rows[0])), 'min_coverage': min_coverage,
                              'entities': included_entities, 'run_ids': included_runs,
                              'threshold': threshold, 'entity_styles': {e: styles[e] for e in included_entities},
                              'presentation_theme': theme,
                              'calculation': 'Valid-duration weighted ECDF with equal run weights' if mode == 'distribution'
                              else 'Interval values with common y limits; gaps blank over each full supplied run time axis'})
    return artifacts


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--windows', required=True)
    p.add_argument('--output-dir', required=True)
    p.add_argument('--mode', choices=['distribution', 'timeline'], default='distribution')
    p.add_argument('--min-coverage', type=float, default=.8)
    p.add_argument('--metric', help='Select an exact normalized metric name')
    p.add_argument('--direction', help='Select an exact normalized direction')
    p.add_argument('--run-id', action='append', help='Select a recording; repeat for multiple recordings')
    p.add_argument('--threshold', type=float, help='Optional dashed threshold line in timeline units')
    p.add_argument('--theme', help='Optional shared report theme overrides')
    p.add_argument('--language', default='en')
    p.add_argument('--labels', help='Optional ecdf/time/runs label mapping')
    a = p.parse_args()
    q, digest = snapshot_json(a.windows)
    protected = [a.windows] + source_paths(q) + ([a.labels] if a.labels else [])
    windows = select_windows(q['windows'], a.metric, a.direction, a.run_id)
    plot(windows, a.output_dir, a.mode, a.min_coverage, protected, a.theme, a.language,
         read_json(a.labels) if a.labels else None, a.threshold,
         window_source={'path': str(Path(a.windows).resolve()), 'sha256': digest})


if __name__ == '__main__':
    main()
