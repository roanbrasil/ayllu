use serde::Deserialize;
use std::collections::HashSet;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Ballot {
    label: String,
    agent: String,
    model: String,
    vote: Option<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Decision {
    protocol: String,
    version: String,
    kind: String,
    thread: String,
    ballots: Vec<Ballot>,
    winner: Option<String>,
    status: String,
    verified: bool,
}

pub fn validate(input: &[u8]) -> Result<(), &'static str> {
    let d: Decision = serde_json::from_slice(input).map_err(|_| "Malformed decision")?;
    if d.protocol != "AAP"
        || d.version != "0.1"
        || d.kind != "debate.decision"
        || d.verified
        || d.thread.trim().is_empty()
        || !(2..=3).contains(&d.ballots.len())
    {
        return Err("Invalid decision envelope");
    }
    let mut agents = HashSet::new();
    let labels = &["A", "B", "C"][..d.ballots.len()];
    for (b, label) in d.ballots.iter().zip(labels) {
        if b.label != *label
            || b.agent.trim().is_empty()
            || b.model.trim().is_empty()
            || !agents.insert((&b.agent, &b.model))
        {
            return Err("Invalid participant");
        }
        if let Some(v) = b.vote.as_deref() {
            if v != "ABSTAIN" && !labels.contains(&v) {
                return Err("Unknown vote");
            }
        }
    }
    let winner = d.ballots[0]
        .vote
        .as_deref()
        .filter(|v| labels.contains(v) && d.ballots.iter().all(|b| b.vote.as_deref() == Some(*v)));
    let status = if winner.is_some() {
        "consensus"
    } else {
        "needs_review"
    };
    if d.status != status || d.winner.as_deref() != winner {
        return Err("Outcome contradicts ballots");
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    const SPLIT: &str = include_str!("../split.json");
    #[test]
    fn split_requires_review() {
        assert!(validate(SPLIT.as_bytes()).is_ok());
        assert!(validate(SPLIT.replace("needs_review", "consensus").as_bytes()).is_err());
        assert!(validate(SPLIT.replace("false", "true").as_bytes()).is_err());
    }
    #[test]
    fn consensus_requires_all_votes() {
        let mut d: serde_json::Value = serde_json::from_str(SPLIT).unwrap();
        d["status"] = "consensus".into();
        d["winner"] = "A".into();
        d["ballots"][0]["vote"] = "A".into();
        assert!(validate(d.to_string().as_bytes()).is_ok());
        for v in ["ABSTAIN", "C", "B"] {
            d["ballots"][0]["vote"] = v.into();
            assert!(validate(d.to_string().as_bytes()).is_err());
        }
    }
}
