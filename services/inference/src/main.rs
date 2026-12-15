use axum::{
    extract::DefaultBodyLimit,
    http::StatusCode,
    routing::{get, post},
    Json, Router,
};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{env, fs, net::SocketAddr};

#[derive(Deserialize)]
struct Request {
    description: String,
}

#[derive(Serialize)]
struct Error {
    error: String,
}

async fn health() -> Json<Value> {
    Json(json!({"status": "ok", "service": "scopeatlas-inference", "engine": "rust-rules-v1"}))
}

async fn taxonomy() -> Result<Json<Value>, (StatusCode, Json<Error>)> {
    let path = env::var("TAXONOMY_PATH")
        .unwrap_or_else(|_| "../../taxonomy/versions/1.1.0.json".into());
    let text = fs::read_to_string(path).map_err(|_| {
        (StatusCode::INTERNAL_SERVER_ERROR, Json(Error { error: "taxonomy unavailable".into() }))
    })?;
    let parsed = serde_json::from_str(&text).map_err(|_| {
        (StatusCode::INTERNAL_SERVER_ERROR, Json(Error { error: "taxonomy invalid".into() }))
    })?;
    Ok(Json(parsed))
}

fn valid_description(description: &str) -> bool {
    !description.trim().is_empty() && description.len() <= 12000
}

async fn classify(Json(req): Json<Request>) -> Result<Json<Value>, (StatusCode, Json<Error>)> {
    if !valid_description(&req.description) {
        return Err((StatusCode::BAD_REQUEST, Json(Error {
            error: "description must contain 1–12000 bytes".into(),
        })));
    }
    let tax = taxonomy().await?.0;
    let clean = req.description.to_lowercase();
    let mut matches = Vec::new();
    if let Some(scopes) = tax["scopes"].as_array() {
        for node in scopes {
            if node["status"].as_str() == Some("deprecated") {
                continue;
            }
            if let (Some(id), Some(label), Some(terms)) = (
                node["id"].as_str(), node["label"].as_str(), node["terms"].as_array()
            ) {
                let found: Vec<String> = terms.iter()
                    .chain(node["aliases"].as_array().into_iter().flatten())
                    .filter_map(Value::as_str)
                    .filter(|term| clean.contains(&term.to_lowercase()))
                    .map(str::to_string)
                    .collect();
                if !found.is_empty() {
                    matches.push((id.to_string(), label.to_string(), found.join(", ")));
                }
            }
        }
    }
    matches.sort_by(|a, b| b.2.len().cmp(&a.2.len()));
    let unknown = json!({"scope_id": "other.unknown", "label": "Unknown or insufficient detail", "matched_terms": []});
    let primary = matches.first().map(|m| json!({
        "scope_id": m.0, "label": m.1, "matched_terms": m.2.split(", ").collect::<Vec<_>>()
    })).unwrap_or(unknown);
    let secondary: Vec<Value> = matches.iter().skip(1).map(|m| json!({
        "scope_id": m.0, "label": m.1, "matched_terms": m.2.split(", ").collect::<Vec<_>>()
    })).collect();
    let evidence: Vec<&str> = matches.iter().flat_map(|m| m.2.split(", ")).collect();
    let abstained = evidence.is_empty();
    let confidence = if abstained { 0.0 } else { (0.42 + 0.12 * evidence.len() as f64).min(0.94) };
    Ok(Json(json!({
        "primary_scope": primary, "secondary_scopes": secondary,
        "construction_lifecycle": "unknown", "confidence_score": confidence,
        "novelty_score": if abstained { 1.0 } else { 1.0 - confidence },
        "abstained": abstained, "review_status": "unreviewed_heuristic",
        "method": "rust_deterministic_weak_label_rules", "taxonomy_version": tax["taxonomy_version"],
        "extracted_entities": [], "evidence_terms": evidence
    })))
}

#[tokio::main]
async fn main() {
    let app = Router::new()
        .route("/health", get(health))
        .route("/api/v1/taxonomy", get(taxonomy))
        .route("/api/v1/classify", post(classify))
        .layer(DefaultBodyLimit::max(16 * 1024));
    let addr: SocketAddr = env::var("INFERENCE_ADDR")
        .unwrap_or_else(|_| "0.0.0.0:8081".into())
        .parse().expect("valid INFERENCE_ADDR");
    let listener = tokio::net::TcpListener::bind(addr).await.expect("bind inference listener");
    println!("ScopeAtlas Rust inference listening on {addr}");
    axum::serve(listener, app).await.expect("serve inference");
}

#[cfg(test)]
mod tests {
    use super::valid_description;
    #[test] fn rejects_empty_description() { assert!(!valid_description("  ")); }
    #[test] fn bounds_description_size() { assert!(valid_description("roof repair")); assert!(!valid_description(&"x".repeat(12_001))); }
}
