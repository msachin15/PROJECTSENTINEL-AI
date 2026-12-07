"""Plotly figures for schedules. The figures display scheduler output; they do not calculate it."""

from __future__ import annotations

import networkx as nx
import plotly.graph_objects as go

from schemas.schedule_models import ScheduleResult
from services.schedule_engine import build_dependency_graph


def gantt_figure(schedule: ScheduleResult, title: str) -> go.Figure:
    """Horizontal bars from earliest start, sized by duration. Critical tasks are drawn in red."""

    # Reverse so the first task sits at the top of the chart.
    ordered = list(reversed(schedule.tasks))
    figure = go.Figure()
    figure.add_bar(
        orientation="h",
        y=[f"{task.task_id}  {task.task_name}" for task in ordered],
        x=[task.duration_days for task in ordered],
        base=[task.earliest_start for task in ordered],
        marker_color=["#FF6B6B" if task.is_critical else "#4DA3FF" for task in ordered],
        customdata=[
            [task.start_date, task.finish_date, task.total_float, "Critical" if task.is_critical else "Float"]
            for task in ordered
        ],
        hovertemplate="%{y}<br>%{customdata[0]} to %{customdata[1]}<br>float %{customdata[2]} working days"
        "<br>%{customdata[3]}<extra></extra>",
        showlegend=False,
    )
    figure.update_layout(
        title=title,
        xaxis_title="Working-day offset from project start",
        height=max(340, 48 * len(ordered) + 80),
        margin=dict(l=20, r=20, t=50, b=40),
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    return figure


def dependency_figure(tasks: list[dict], critical_ids: set[str] | None = None) -> go.Figure:
    """Lay tasks out by dependency generation. Critical tasks, when supplied, are drawn in red."""

    graph = build_dependency_graph(tasks)
    critical_ids = critical_ids or set()
    layers = list(nx.topological_generations(graph))
    positions: dict[str, tuple[int, int]] = {}
    for column, layer in enumerate(layers):
        for row, node in enumerate(layer):
            positions[node] = (column, -row)
    edge_x: list[float | None] = []
    edge_y: list[float | None] = []
    for source, target in graph.edges:
        x0, y0 = positions[source]
        x1, y1 = positions[target]
        edge_x.extend([x0, x1, None])
        edge_y.extend([y0, y1, None])
    figure = go.Figure()
    figure.add_scatter(x=edge_x, y=edge_y, mode="lines", line=dict(color="#6B7685", width=2), hoverinfo="skip")
    figure.add_scatter(
        x=[positions[node][0] for node in graph.nodes],
        y=[positions[node][1] for node in graph.nodes],
        mode="markers+text",
        text=list(graph.nodes),
        textposition="top center",
        marker=dict(
            size=28,
            color=["#FF6B6B" if node in critical_ids else "#4DA3FF" for node in graph.nodes],
        ),
        hoverinfo="text",
        showlegend=False,
    )
    figure.update_layout(
        title="Dependency graph (red is on a critical path in this schedule)",
        height=420,
        xaxis=dict(visible=False),
        yaxis=dict(visible=False),
        margin=dict(l=20, r=20, t=50, b=20),
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
    )
    return figure


def duration_figure(original_days: int, proposed_days: int) -> go.Figure:
    """Two bars comparing baseline duration with the scenario. The numbers are already calculated."""

    figure = go.Figure()
    figure.add_bar(
        x=["Original baseline", "Proposed scenario"],
        y=[original_days, proposed_days],
        marker_color=["#4DA3FF", "#FFC46B"],
        text=[f"{original_days} days", f"{proposed_days} days"],
        textposition="outside",
    )
    figure.update_layout(
        title="Project duration",
        yaxis_title="Working days",
        height=360,
        showlegend=False,
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(t=50, b=40),
    )
    return figure
