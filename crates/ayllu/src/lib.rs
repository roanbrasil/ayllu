//! Validate agent decisions locally.
//!
//! ```
//! assert!(ayllu::aap::validate(b"{}").is_err());
//! ```

/// Ayllu Agentic Protocol decision verification.
pub mod aap;
#[cfg(feature = "ai-native")]
pub mod ai_native;
