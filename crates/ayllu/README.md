# Ayllu for Rust

Add `ayllu = { path = "crates/ayllu" }` from the repository root.
Validate a decision and wrap it for MCP without connecting to a broker.

```rust
fn wrap(input: &str) -> Result<String, &'static str> {
    ayllu::aap::validate(input.as_bytes())?;
    ayllu::ai_native::Profile::aap()?.pack(&["mcp@2025-11-25"], input)
}
```

Disable default features for AAP alone. P2P and Sinew run as separate processes.

[Releases](https://github.com/roanbrasil/ayllu/releases) · [Tags](https://github.com/roanbrasil/ayllu/tags)

[<img src="logo-192.webp" width="34" alt="daath.ai"> Developed by daath.ai](https://daath.ai)
