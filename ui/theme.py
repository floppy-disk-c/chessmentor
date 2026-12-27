import streamlit as st


def apply_theme():
    st.markdown(
        """
        <style>
        :root {
            color-scheme: dark;
            --cm-bg: #171a18;
            --cm-sidebar: #1d211e;
            --cm-panel: #222724;
            --cm-panel-raised: #292f2b;
            --cm-border: rgba(233, 239, 232, .10);
            --cm-text: #e8ece8;
            --cm-muted: #a0aaa2;
            --cm-green: #81b64c;
            --cm-green-bright: #a4d05d;
            --cm-red: #df7470;
            --cm-gold: #d3b261;
        }
        .stApp {
            color: var(--cm-text);
            background: var(--cm-bg);
        }
        [data-testid="stAppViewContainer"] {
            background:
                radial-gradient(ellipse at 86% 0%, rgba(129,182,76,.055), transparent 38%),
                var(--cm-bg);
        }
        [data-testid="stMainBlockContainer"] {
            max-width: 1680px;
            padding-top: 1.5rem;
            padding-bottom: 3rem;
        }
        [data-testid="stSidebar"] {
            background: var(--cm-sidebar);
            border-right: 1px solid var(--cm-border);
        }
        [data-testid="stSidebar"] > div:first-child {
            padding-top: 1.15rem;
        }
        [data-testid="stHeader"] { background: rgba(23,26,24,.92); }
        h1, h2, h3, h4 {
            color: var(--cm-text);
            letter-spacing: -.025em;
        }
        p, li, label { color: #d1d8d2; }
        [data-testid="stCaptionContainer"],
        [data-testid="stMetricLabel"] { color: var(--cm-muted); }
        [data-testid="stMetric"] {
            background: var(--cm-panel);
            border: 1px solid var(--cm-border);
            border-radius: 6px;
            padding: .8rem 1rem;
        }
        [data-testid="stMetricValue"] {
            color: var(--cm-green-bright);
            font-weight: 700;
            font-variant-numeric: tabular-nums;
        }
        [data-testid="stVerticalBlockBorderWrapper"] > div {
            background: var(--cm-panel);
            border-color: var(--cm-border);
            border-radius: 6px;
            box-shadow: none;
        }
        .stButton > button, .stLinkButton > a {
            min-height: 2.45rem;
            color: var(--cm-text);
            background: var(--cm-panel-raised);
            border: 1px solid var(--cm-border);
            border-radius: 4px;
            font-weight: 620;
            transition: background .16s ease, border-color .16s ease;
        }
        .stButton > button:hover, .stLinkButton > a:hover {
            color: #fff;
            background: #343c36;
            border-color: rgba(164,208,93,.55);
            box-shadow: none;
            transform: none;
        }
        .stButton > button[kind="primary"] {
            color: #f5faef;
            background: #527d35;
            border-color: #638f43;
        }
        [data-testid="stTextInput"] input,
        [data-testid="stTextArea"] textarea,
        [data-testid="stSelectbox"] [data-baseweb="select"] > div {
            color: var(--cm-text);
            background: #191d1a;
            border-color: var(--cm-border);
            border-radius: 4px;
        }
        [data-testid="stTabs"] [role="tab"] {
            color: var(--cm-muted);
        }
        [data-testid="stTabs"] [role="tab"][aria-selected="true"] {
            color: var(--cm-green-bright);
        }
        [data-testid="stTabs"] [data-baseweb="tab-highlight"] {
            background: var(--cm-green);
        }
        [data-testid="stExpander"] {
            background: var(--cm-panel);
            border: 1px solid var(--cm-border);
            border-radius: 5px;
        }
        [data-testid="stProgressBar"] > div > div {
            background: var(--cm-green);
        }
        hr { border-color: var(--cm-border); }
        a { color: var(--cm-green-bright); }
        .cm-eyebrow {
            color: var(--cm-muted);
            font-size: .72rem;
            font-weight: 750;
            letter-spacing: .12em;
            text-transform: uppercase;
        }
        .cm-badge {
            display: inline-block;
            padding: .18rem .48rem;
            border: 1px solid var(--cm-border);
            border-radius: 3px;
            color: #cbd4cb;
            font-size: .7rem;
            font-weight: 700;
            letter-spacing: .03em;
            text-transform: uppercase;
        }
        .cm-move-strip {
            max-height: 205px;
            overflow-y: auto;
            padding: .45rem;
            background: #1b1f1c;
            border: 1px solid var(--cm-border);
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
            font-size: .82rem;
            line-height: 1.8;
        }
        @media (max-width: 680px) {
            [data-testid="stMainBlockContainer"] {
                padding-left: .85rem;
                padding-right: .85rem;
            }
            [data-testid="stHorizontalBlock"] {
                flex-wrap: wrap;
                gap: .6rem;
            }
            [data-testid="stHorizontalBlock"] > [data-testid="column"] {
                flex: 1 1 100%;
                min-width: 100%;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
