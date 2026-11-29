"""Plot recorded comparison or causal-tool results without fitting new models."""

import argparse
from collections import Counter
import hashlib
import json
import tempfile
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt

from common import finite_number, sha256, write_json
from investigation_io import snapshot_json
from plot_style import context, publish_figures
from report_design import ASSETS, load_theme


LABELS = {
    'en': {'difference': 'Difference: target minus reference', 'pairs': 'Matched pairs',
           'conditions': 'Matched conditions and exclusions', 'equal_pair_mean': 'Equal-pair mean',
           'coverage': 'matched / registered runs', 'reference': 'Reference', 'target': 'Target',
           'usable_time': 'valid time', 'incomplete_time': 'Matched cells with incomplete observation time',
           'comparison': 'Comparison results',
           'association': 'Conditional association by recording', 'coefficient': 'Exposure coefficient',
           'temporal_holdout': 'Temporal holdout by recording',
           'independent_unit_holdout': 'Independent-unit holdout by recording',
           'prediction_delta': 'Baseline minus expanded MSE; positive is improvement',
           'paired_difference': 'Difference: exposed minus control', 'independent': 'independent units with estimates',
           'held_out_support': 'held-out units with scores / total', 'ci': 'Line: reported 95% interval',
           'conditional_effect': 'Paired effect, conditional on declared design',
           'paired_association': 'Observed paired association', 'no_values': 'No numerical estimates on this page',
           'no_comparison': 'No comparison requested', 'percentage_points': 'percentage points',
           'exposure': 'Exposure', 'outcome': 'Outcome', 'nominal_lag': 'Nominal lag', 'inference': 'Inference',
           'scored_rows': 'scored rows', 'included_rows': 'included rows', 'conditions_n': 'conditions',
           'condition_cells': 'matched pair-condition cells',
           'recordings_n': 'recordings', 'unknown_unit': 'unknown unit'},
    'zh-CN': {'difference': '差值：目标减参考', 'pairs': '匹配配对', 'conditions': '匹配条件与排除记录',
              'equal_pair_mean': '配对等权均值', 'coverage': '匹配录制数／登记录制数',
              'reference': '参考侧', 'target': '目标侧', 'downlink': '下行', 'uplink': '上行',
              'usable_time': '有效时长比例', 'incomplete_time': '观测时长不完整的匹配单元',
              'comparison': '比较结果', 'association': '逐录制条件关联',
              'coefficient': '暴露变量系数', 'temporal_holdout': '逐录制时间留出',
              'independent_unit_holdout': '独立单位留出中的逐录制结果',
              'prediction_delta': '基线减扩展模型 MSE，正值表示改善', 'paired_difference': '差值：暴露组减对照组',
              'independent': '有估计结果的独立单位数', 'held_out_support': '有评分的留出单位数／总数',
              'ci': '线段表示已报告的 95% 区间', 'conditional_effect': '声明设计条件下的配对干预效果',
              'paired_association': '观测配对关联', 'no_values': '本页无数值估计', 'no_comparison': '未请求对比',
              'exposure': '暴露变量', 'outcome': '结果变量', 'nominal_lag': '名义滞后', 'inference': '推断',
              'percentage_points': '百分点', 'scored_rows': '评分行数', 'included_rows': '纳入行数',
              'conditions_n': '条件数', 'condition_cells': '匹配的配对×条件单元',
              'recordings_n': '录制数', 'unknown_unit': '单位未知'},
}

STATUS_ZH = {'partial': '部分完成', 'unsupported': '不支持', 'failed': '失败', 'planned': '计划中',
             'executed': '已执行', 'descriptive_paired': '描述性配对', 'not_identified': '未识别',
             'not_requested': '未请求', 'not_resolved': '未解析', 'clock_bound_declared': '已声明时钟界',
             'unmatched_reference': '参考侧未匹配', 'unmatched_target': '目标侧未匹配',
             'excluded_reference': '参考侧已排除', 'excluded_target': '目标侧已排除', 'excluded': '已排除',
             'blocked_no_common_support': '无共同支持', 'blocked_no_eligible_pairs': '无合格配对'}


def locator(pointer):
    return {'type': 'json_pointer', 'pointer': pointer}


def mark(label, status, pointer, fields=None, field=None, **details):
    value = None if field is None else finite_number(fields[field], field)
    return {'label': str(label), 'status': status, 'value': value,
            'locator': locator(pointer if field is None else pointer + '/' + field), **details}


def panel(kind, label, rows, unit=None, axis_label=None):
    values = [row['value'] for row in rows if row['value'] is not None]
    values += [bound for row in rows for bound in row.get('ci95', [])]
    bounds = None
    if values:
        low, high = min(0, min(values)), max(0, max(values))
        pad = max(abs(high), abs(low)) * .12 or .5
        bounds = [finite_number(low-pad, 'axis lower bound'), finite_number(high+pad, 'axis upper bound')]
    return {'kind': kind, 'label': label, 'unit': unit, 'axis_label': axis_label, 'axis_bounds': bounds,
            'zero_reference': 0 if values else None, 'rows': rows}


def comparison_sections(payload, labels):
    comparisons = payload.get('comparisons')
    if not isinstance(comparisons, list) or not isinstance(payload.get('summaries'), list):
        raise ValueError('Pass an existing compare_runs.py JSON result with comparisons and summaries')
    if not comparisons:
        rows = [mark(labels['no_comparison'], 'not_requested', '/comparisons')]
        yield ('no-comparison',), '/comparisons', labels['comparison'], 'not_requested', None, {}, [panel('status', '', rows)]
    for index, result in enumerate(comparisons):
        pointer = f'/comparisons/{index}'
        status = result['status']
        if 'target' not in result:
            rows = [mark(labels['comparison'], status, pointer, reason=result['reason'])]
            yield ('blocked', index), pointer, labels['comparison'], status, None, {'cohorts': result['cohorts']}, [panel('status', '', rows)]
            continue
        reference, target = result['reference'], result['target']
        direction, metric, source_unit = result['direction'], result['metric'], result['unit']
        unit = labels['percentage_points'] if source_unit == '%' else source_unit
        direction_label = labels.get(direction, direction)
        context_title = f"{labels['target']} {target} | {labels['reference']} {reference} | {direction_label} | {metric}"
        support = {key: result[key] for key in ['n_pairs', 'common_conditions', 'reference_cohort', 'target_cohort']}
        incomplete_by_pair = Counter(row['pair_id'] for row in result['condition_contrasts']
                                     if row['incomplete_observation'])
        support['incomplete_time_cells'] = sum(incomplete_by_pair.values())

        def time_support(incomplete, total):
            return ({'incomplete_observation': True, 'note': f"{labels['incomplete_time']}: {incomplete}/{total}"}
                    if incomplete else {})

        pair_rows = []
        if result['mean_target_minus_reference'] is not None:
            mean = mark(labels['equal_pair_mean'], status, pointer, result, 'mean_target_minus_reference',
                        n=result['n_pairs'], n_label=labels['pairs'], summary=True,
                        **time_support(support['incomplete_time_cells'], result['common_conditions']))
            if result['ci95'] is not None:
                low, high = [finite_number(value, 'CI bound') for value in result['ci95']]
                if low > high:
                    raise ValueError('Comparison confidence interval is reversed')
                mean.update(ci95=[low, high], ci95_locator=locator(pointer+'/ci95'))
            pair_rows.append(mean)
        else:
            pair_rows.append(mark(labels['pairs'], status, pointer))
        for i, row in enumerate(result['pair_contrasts']):
            pair_rows.append(mark(row['pair_id'], 'executed', f'{pointer}/pair_contrasts/{i}', row,
                                  'target_minus_reference', n=row['n_conditions'], n_label=labels['conditions_n'],
                                  **time_support(incomplete_by_pair[row['pair_id']], row['n_conditions'])))
        conditions = []
        for i, row in enumerate(result['condition_contrasts']):
            coverage = {key: row[key] for key in ['reference_valid_time_fraction', 'target_valid_time_fraction']}
            fractions = ['?' if value is None else f'{value:.0%}' for value in coverage.values()]
            observation = labels['usable_time']+' '+ '/'.join(fractions)
            conditions.append(mark(f"{row['pair_id']} / {row['condition']}", 'executed',
                                   f'{pointer}/condition_contrasts/{i}', row, 'target_minus_reference',
                                   note=observation, incomplete_observation=row['incomplete_observation'], **coverage))
        for side in ['reference', 'target']:
            for i, key in enumerate(result['unmatched_'+side]):
                conditions.append(mark(f'{key[2]} / {key[1]}', 'unmatched_'+side, f'{pointer}/unmatched_{side}/{i}'))
            key = side+'_cohort'
            for i, exclusion in enumerate(result[key]['excluded_before_matching']):
                conditions.append(mark(exclusion['run_id'], 'excluded_'+side,
                                       f'{pointer}/{key}/excluded_before_matching/{i}', reason=', '.join(exclusion['reasons'])))
        figures = [panel('pairs', labels['pairs'], pair_rows, unit, labels['difference'])]
        if conditions:
            figures.append(panel('conditions', labels['conditions'], conditions, unit, labels['difference']))
        yield (reference, target, direction, metric, source_unit), pointer, context_title, status, 'descriptive_paired', support, figures


def recording_rows(result, path, field, count, labels):
    rows = []
    count_label = labels['scored_rows' if count == 'test_rows' else 'included_rows']
    for index, item in enumerate(result['recordings']):
        details = {'unit_id': item['unit_id']}
        if count in item:
            details.update(n=len(item[count]), n_label=count_label)
        if 'reason' in item:
            details['reason'] = item['reason']
        rows.append(mark(item['recording_id'], item['status'], f'{path}/recordings/{index}', item,
                         field if item['status'] == 'executed' else None, **details))
    return rows


def independent_rows(result, path, labels):
    rows = []
    for index, hold in enumerate(result['held_out_units']):
        pointer = f'{path}/held_out_units/{index}'
        identity = hold.get('unit_id') or labels['unknown_unit']
        if hold['status'] != 'executed':
            rows.append(mark(identity, hold['status'], pointer, reason=hold.get('reason')))
        for i, item in enumerate(hold.get('recordings', [])):
            rows.append(mark(f"{identity} / {item['recording_id']}", 'executed', f'{pointer}/recordings/{i}',
                             item, 'delta_mse', n=len(item['test_rows']), n_label=labels['scored_rows'],
                             unit_status=hold['status']))
        for i, item in enumerate(hold.get('excluded_recordings', [])):
            rows.append(mark(f"{identity} / {item['recording_id']}", 'excluded',
                             f'{pointer}/excluded_recordings/{i}', reason=item['reason']))
    return rows


def causal_sections(payload, labels):
    if type(payload.get('schema_version')) is not int or payload['schema_version'] != 1 or not isinstance(payload.get('analyses'), list) or not payload['analyses']:
        raise ValueError('Pass a causal_analysis.py JSON result with a nonempty schema version 1 analyses list')
    variables = payload['configuration']['variables']
    for index, task in enumerate(payload['analyses']):
        path = f'/analyses/{index}'
        identity, status, result = task['id'], task['status'], task.get('result')
        support = {'analysis_id': identity, 'requested_method': task['requested_method'], 'method': task.get('method')}
        if result is None:
            rows = [mark(identity, status, path, reason=task.get('reason'))]
            yield (identity,), path, identity, status, None, support, [panel('status', '', rows)]
            continue
        claim_type, method = result['claim_type'], task['method']
        support['n_independent_units'] = result['summary']['n_independent_units']
        outcome = task['configuration']['outcome']
        exposure = task['configuration']['exposure']
        support.update(outcome=outcome, exposure=exposure)
        unit = variables[outcome]['unit']
        pointer = path+'/result'
        if method == 'adjusted_association' and claim_type == 'association':
            rows = recording_rows(result, pointer, 'coefficient', 'included_rows', labels)
            figures = [panel('association', labels['association'], rows, result['coefficient_unit'], labels['coefficient'])]
        elif method == 'lagged_prediction' and claim_type == 'incremental_prediction':
            support.update(nominal_lag_s=result['nominal_lag_s'], timing_interpretation=result['timing_interpretation'],
                           n_held_out_units=sum('unit_id' in entry for entry in result['held_out_units']),
                           n_held_out_units_with_scores=sum(bool(entry.get('recordings')) for entry in result['held_out_units']))
            rows = recording_rows(result, pointer, 'delta_mse', 'test_rows', labels)
            unit = f'({unit})²'
            figures = [panel('temporal_holdout', labels['temporal_holdout'], rows, unit, labels['prediction_delta']),
                       panel('independent_unit_holdout', labels['independent_unit_holdout'],
                             independent_rows(result, pointer, labels), unit, labels['prediction_delta'])]
        elif method == 'paired_contrast':
            inference = result['inference']
            expected = 'intervention_effect' if inference['status'] == 'executed' else 'association'
            if claim_type != expected:
                raise ValueError('Paired result claim_type disagrees with its inference status')
            support.update(inference_status=inference['status'], design_type=result['design']['type'],
                           inference_reason=inference.get('reason'), n_excluded_units=len(result['excluded_units']))
            rows = []
            if result['summary']['equal_unit_mean'] is not None:
                rows.append(mark(labels['equal_pair_mean'], 'executed', pointer+'/summary', result['summary'], 'equal_unit_mean',
                                 n=support['n_independent_units'], n_label=labels['pairs'], summary=True))
            for i, item in enumerate(result['pairs']):
                rows.append(mark(item['unit_id'], item['status'], f'{pointer}/pairs/{i}', item, 'difference',
                                 n=len(item['recording_ids']), n_label=labels['recordings_n']))
            for i, item in enumerate(result['excluded_units']):
                rows.append(mark(item['unit_id'], 'excluded', f'{pointer}/excluded_units/{i}', reason=item['reason']))
            label = labels['conditional_effect'] if claim_type == 'intervention_effect' else labels['paired_association']
            figures = [panel('paired_contrast', label, rows, labels['percentage_points'] if unit == '%' else unit,
                             labels['paired_difference'])]
        else:
            raise ValueError('Unsupported recorded result method or claim type: '+str(method))
        title = f"{identity} | {labels['exposure']}: {exposure} | {labels['outcome']}: {outcome}"
        yield (identity,), path, title, status, claim_type, support, figures


def wrap_pixels(text, renderer, font, available):
    """Wrap at measured glyph width, breaking long unspaced labels as needed."""
    lines = []
    for line in text.split('\n'):
        remaining = line
        while renderer.get_text_width_height_descent(remaining, font, False)[0] > available:
            lower, upper = 1, len(remaining)
            while upper-lower > 1:
                middle = (lower+upper)//2
                if renderer.get_text_width_height_descent(remaining[:middle], font, False)[0] <= available:
                    lower = middle
                else:
                    upper = middle
            whitespace = remaining.rfind(' ', 0, lower+1)
            split = whitespace if whitespace > 0 else lower
            lines.append(remaining[:split].rstrip())
            remaining = remaining[split:].lstrip()
        lines.append(remaining)
    return '\n'.join(lines)


def draw(page, title, details, path, theme, labels, status_text):
    rows = page['rows']
    width, font_size = theme['plot_width_in'], theme['plot_font_pt']
    fig, ax = plt.subplots(figsize=(width, 3), dpi=190, layout='constrained')
    try:
        canvas = fig.canvas.get_renderer()
        pixel_width = fig.bbox.width
        headline = fig.text(.035, 1, '', va='top', weight='semibold', fontsize=font_size, in_layout=False)
        description = fig.text(.035, 1, '', va='top', fontsize=font_size-1, in_layout=False)
        headline.set_text(wrap_pixels(' | '.join(part for part in [title, page['label']] if part), canvas,
                                      headline.get_fontproperties(), pixel_width*.93))
        description.set_text(wrap_pixels(details, canvas, description.get_fontproperties(), pixel_width*.93))
        headline_height = headline.get_window_extent(canvas).height/fig.dpi
        description_height = description.get_window_extent(canvas).height/fig.dpi
        header_height = .25+headline_height+description_height

        tick_font = ax.yaxis.get_major_ticks(1)[0].label1.get_fontproperties()
        tick_labels, centers = [], []
        row_spans = 0
        for row in rows:
            label = row['label']
            if row['value'] is None:
                label += ' ['+status_text(row['status'])+']'
            if 'n' in row:
                label += f" ({row['n_label']}={row['n']})"
            if row.get('incomplete_observation'):
                label += '\n'+row['note']
            text = wrap_pixels(label, canvas, tick_font, pixel_width*.33)
            span = text.count('\n') + 1.7
            centers.append(row_spans+span/2)
            row_spans += span
            tick_labels.append(text)

        chart_height = max(2.4, 1.25+row_spans*font_size/48)
        height = header_height+chart_height
        fig.set_size_inches(width, height)
        headline.set_y(1-.10/height)
        description.set_y(1-(.15+headline_height)/height)
        fig.get_layout_engine().set(rect=(0, 0, 1, chart_height/height))
        ax.set_yticks(centers, tick_labels)
        ax.set_ylim(max(1, row_spans), 0)
        if page['axis_bounds'] is None:
            ax.set_xticks([])
            ax.spines['bottom'].set_visible(False)
            message = ax.text(.5, .5, '', ha='center', va='center', transform=ax.transAxes)
            message.set_text(wrap_pixels(labels['no_values'], canvas, message.get_fontproperties(), pixel_width*.48))
        else:
            ax.axvline(0, linestyle='--', linewidth=1, color=theme['muted_color'])
            ax.set_xlim(*page['axis_bounds'])
            axis_label = f"{page['axis_label']} ({page['unit']})"
            ax.set_xlabel(wrap_pixels(axis_label, canvas, ax.xaxis.label.get_fontproperties(), pixel_width*.57))
            ax.grid(axis='x', alpha=.2)
            for center, row in zip(centers, rows):
                if row['value'] is None:
                    continue
                color = theme['series_colors'][0]
                if 'ci95' in row:
                    ax.hlines(center, *row['ci95'], color=color, linewidth=2)
                marker = 'D' if row.get('summary') else 'o'
                ax.plot(row['value'], center, marker=marker, fillstyle='none' if row.get('incomplete_observation') else 'full',
                        color=color, linestyle='none')
        fig.savefig(path, dpi=fig.dpi)
    finally:
        plt.close(fig)


def plot_results(source, output_dir, kind, language='en', theme_path=None):
    if language not in LABELS:
        raise ValueError('Supported plot languages are en and zh-CN')
    labels = LABELS[language]
    statuses = STATUS_ZH if language == 'zh-CN' else {}

    def status_text(value):
        return statuses.get(value, value.replace('_', ' '))

    source, root = Path(source).resolve(), Path(output_dir).absolute()
    if root.exists() or root.is_symlink():
        raise ValueError('Output directory must be fresh: '+str(root))
    payload, source_hash = snapshot_json(source)
    if not isinstance(payload, dict):
        raise ValueError('Expected a JSON result object')
    theme_paths = [ASSETS/'theme.json'] + ([Path(theme_path).resolve()] if theme_path else [])
    protected = {path: sha256(path) for path in theme_paths}
    protected[source] = source_hash
    theme = load_theme(theme_path)
    select = {'comparison': comparison_sections, 'causal': causal_sections}[kind]
    sections = list(select(payload, labels))
    identities = [identity for identity, *_ in sections]
    if len(set(identities)) != len(identities):
        raise ValueError('Duplicate comparison or analysis identities')
    with tempfile.TemporaryDirectory(prefix='plots-') as temporary, context(theme), plt.rc_context({'text.parse_math': False}):
        staging = Path(temporary)
        artifacts = []
        for identity, pointer, title, status, claim_type, support, panels in sections:
            name = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode('utf-8')).hexdigest()[:14]
            notes = [status_text(status)]
            if 'reference_cohort' in support:
                notes.append(f"{labels['pairs']}={support['n_pairs']} | {labels['condition_cells']}={support['common_conditions']}")
                coverage = []
                for side in ['reference', 'target']:
                    cohort = support[side+'_cohort']
                    coverage.append(f"{labels[side]} {cohort['matched_runs']}/{cohort['registered_runs']}")
                notes.append(labels['coverage']+': '+', '.join(coverage))
            if 'inference_status' in support and support['inference_status'] != status:
                notes.append(labels['inference']+' '+status_text(support['inference_status']))
            if 'nominal_lag_s' in support:
                notes.append(f"{labels['nominal_lag']}: {support['nominal_lag_s']:g} s ({status_text(support['timing_interpretation'])})")
            for item in panels:
                rows = item['rows']
                panel_notes = notes[:]
                if item['kind'] == 'independent_unit_holdout':
                    panel_notes.append(f"{labels['held_out_support']}: {support['n_held_out_units_with_scores']}/{support['n_held_out_units']}")
                elif 'n_independent_units' in support:
                    panel_notes.append(f"{labels['independent']}={support['n_independent_units']}")
                pages = max(1, (len(rows)+11)//12)
                for page in range(pages):
                    figure_id = f'{kind}-{name}-{item["kind"]}-{page+1}'
                    filename = figure_id+'.png'
                    visible = {**item, 'rows': rows[page*12:(page+1)*12]}
                    page_notes = panel_notes + ([labels['ci']] if any('ci95' in row for row in visible['rows']) else [])
                    draw(visible, title, ' | '.join(page_notes), staging/filename, theme, labels, status_text)
                    artifacts.append({'id': figure_id, 'path': str((root/filename).resolve()),
                                      'sha256': sha256(staging/filename), 'kind': kind, 'status': status,
                                      'analysis_id': support.get('analysis_id'), 'claim_type': claim_type, 'title': title,
                                      'page': page+1, 'pages': pages, 'panels': [visible], 'support': support,
                                      'source': {'path': str(source), 'sha256': source_hash, 'locator': locator(pointer)}})
        write_json(staging/'figures.json', artifacts, protected)
        if any(sha256(path) != digest for path, digest in protected.items()):
            raise ValueError('Plot input changed during rendering; no figures were published')
        publish_figures(staging, root)
    return artifacts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--comparison', help='compare_runs.py JSON result')
    inputs.add_argument('--causal', help='causal_analysis.py JSON result')
    parser.add_argument('--output-dir', required=True, help='Fresh directory for PNGs and figures.json')
    parser.add_argument('--language', choices=tuple(LABELS), default='en')
    parser.add_argument('--theme', help='Optional shared theme overrides JSON')
    args = parser.parse_args()
    kind = 'comparison' if args.comparison else 'causal'
    try:
        plot_results(args.comparison or args.causal, args.output_dir, kind, args.language, args.theme)
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
