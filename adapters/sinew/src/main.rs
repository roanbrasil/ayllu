use sinew_core::{providers::from_spec, ChatRequest, Message};
use std::io::{self, Read};

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut prompt = String::new();
    io::stdin().read_to_string(&mut prompt)?;
    let name = std::env::args().nth(1).ok_or("missing local model")?;
    let model = from_spec(&format!("ollama:{name}"))?;
    let request = ChatRequest::new(vec![Message::user(prompt)]).with_max_tokens(512);
    let reply = model.chat(request).await?;
    println!("{}", serde_json::json!({"text":reply.message.content, "usage":reply.usage}));
    Ok(())
}
