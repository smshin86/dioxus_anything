mod source;

use axum::{
    Json, Router,
    extract::{Query, State},
    http::StatusCode,
    response::{Html, IntoResponse, Response},
    routing::get,
};
use dioxus::prelude::*;
use reqwest::Client;
use serde::Deserialize;
use source::{Operation, REPLAY_PATH};
use std::sync::Arc;

struct AppState {
    operation: Operation,
    client: Client,
}

#[derive(Deserialize)]
struct FormQuery {
    input: Option<String>,
}

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    let operation: Operation = serde_json::from_str(include_str!("../operation.json"))?;
    operation.validate()?;
    let state = Arc::new(AppState {
        operation,
        client: source::client()?,
    });
    let app = Router::new()
        .route("/", get(page))
        .route(REPLAY_PATH, get(api))
        .with_state(state);
    let address =
        std::env::var("DIOXUS_ANYTHING_BIND").unwrap_or_else(|_| "127.0.0.1:8080".to_string());
    let listener = tokio::net::TcpListener::bind(address).await?;
    println!("Dioxus app listening at http://{}", listener.local_addr()?);
    axum::serve(listener, app).await?;
    Ok(())
}

async fn page(State(state): State<Arc<AppState>>, Query(query): Query<FormQuery>) -> Html<String> {
    let (status, content) = match &query.input {
        Some(input) => match state.operation.run(&state.client, input).await {
            Ok(result) => (
                Some(result.status_label()),
                serde_json::to_string_pretty(result.body()).ok(),
            ),
            Err(error) => (None, Some(error.to_string())),
        },
        None => (None, None),
    };
    let body = dioxus::ssr::render_element(rsx! { Page {
        label: state.operation.label.clone(),
        input: query.input.unwrap_or_default(),
        status,
        content,
    }});
    Html(format!(
        concat!(
            "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">",
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">",
            "<title>Dioxus Anything</title><style>{}</style></head><body>{}</body></html>"
        ),
        STYLE, body
    ))
}

async fn api(State(state): State<Arc<AppState>>, Query(query): Query<FormQuery>) -> Response {
    let Some(input) = query.input else {
        return (
            StatusCode::BAD_REQUEST,
            Json(serde_json::json!({"error": "input is required"})),
        )
            .into_response();
    };
    match state.operation.run(&state.client, &input).await {
        Ok(result) => Json(result).into_response(),
        Err(error) => (
            StatusCode::BAD_GATEWAY,
            Json(serde_json::json!({"error": error.to_string()})),
        )
            .into_response(),
    }
}

const STYLE: &str = "body{margin:0;background:#f4f6f7;color:#202831;font:16px system-ui,sans-serif}main{max-width:42rem;margin:12vh auto;padding:0 1.5rem}h1{font-size:clamp(2rem,5vw,3.5rem);letter-spacing:-.04em}form,section{background:white;border:1px solid #dce2e7;border-radius:.75rem;padding:1.25rem;margin:1rem 0}label{display:block;font-weight:600;margin-bottom:.5rem}.controls{display:flex;flex-wrap:wrap;gap:.5rem}input,button{font:inherit;border-radius:.4rem;padding:.65rem .8rem}input{min-width:0;flex:1;border:1px solid #8798a5}button{border:1px solid #105060;background:#105060;color:white;cursor:pointer}pre{overflow:auto;padding:.5rem 0;margin:0}h2{font-size:1rem}output{font-size:.9rem;color:#394b55}";

#[component]
fn Page(label: String, input: String, status: Option<String>, content: Option<String>) -> Element {
    rsx! {
                main {
                    h1 { "{label}" }
                    form { action: "/", method: "get",
                        label { r#for: "input", "Input" }
                        div { class: "controls",
                            input { id: "input", name: "input", value: "{input}" }
                            button { r#type: "submit", "Run" }
                        }
                    }
                    if let Some(content) = content {
                        section { aria_label: "Result",
                            h2 { "Result" }
                            if let Some(status) = status {
                                output { "{status}" }
                            }
                            pre { "{content}" }
                        }
                    }
                }
    }
}
