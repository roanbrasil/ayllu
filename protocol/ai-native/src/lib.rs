//! Local compatibility checks and reversible application-level mappings.
use serde::Deserialize;
use serde_json::{json, value::RawValue, Value};

pub const PARENT: &str = "ai-native/0.1";
pub const LIMIT: usize = 65536;
const BINDINGS: &[&str] = &[
    "mcp@2025-11-25",
    "a2a@1.0",
    "kafka-value@1",
    "chaski-payload@1",
];
const REQUIRED: &[&str] = &["thread", "report-only"];
pub type Result<T> = std::result::Result<T, &'static str>;

#[derive(Deserialize, Debug)]
#[serde(deny_unknown_fields)]
struct Manifest {
    parent: String,
    profile: String,
    operation: String,
    max_bytes: usize,
    requires: Vec<String>,
    bindings: Vec<String>,
}

/// Installed by the application, never constructed from incoming data.
pub struct Adapter {
    pub profile: &'static str,
    pub operation: &'static str,
    pub features: &'static [&'static str],
    pub max_bytes: usize,
    pub validate: fn(&str) -> Result<String>,
}

pub struct Profile {
    manifest: Manifest,
    adapter: Adapter,
}

impl Profile {
    pub fn load(manifest: &str, adapter: Adapter) -> Result<Self> {
        let p: Manifest = serde_json::from_str(manifest).map_err(|_| "invalid_manifest")?;
        if p.parent != PARENT {
            return Err("unsupported_parent");
        }
        if p.max_bytes == 0
            || p.max_bytes > LIMIT.min(adapter.max_bytes)
            || p.bindings.is_empty()
            || p.bindings.iter().any(|b| !BINDINGS.contains(&b.as_str()))
        {
            return Err("incompatible_constraints");
        }
        if p.profile != adapter.profile
            || p.operation != adapter.operation
            || p.requires != adapter.features
            || p.profile.is_empty()
            || p.operation.is_empty()
        {
            return Err("unsupported_profile");
        }
        Ok(Self {
            manifest: p,
            adapter,
        })
    }

    pub fn aap() -> Result<Self> {
        Self::load(include_str!("../aap.json"), aap_adapter())
    }

    fn required(&self) -> Vec<&str> {
        let mut all = REQUIRED.to_vec();
        for feature in &self.manifest.requires {
            if !all.contains(&feature.as_str()) {
                all.push(feature)
            }
        }
        all
    }

    pub fn negotiate<'a>(&self, offers: &[&'a str], supported: &[&str]) -> Result<&'a str> {
        if self.required().iter().any(|f| !supported.contains(f)) {
            return Err("missing_capability");
        }
        offers
            .iter()
            .copied()
            .find(|b| self.manifest.bindings.iter().any(|v| v == b))
            .ok_or("no_common_binding")
    }

    fn check(&self, payload: &str) -> Result<String> {
        if payload.len() > self.manifest.max_bytes {
            return Err("payload_too_large");
        }
        let thread = (self.adapter.validate)(payload)?;
        if thread.trim().is_empty() {
            return Err("missing_thread");
        }
        Ok(thread)
    }

    pub fn pack(&self, offers: &[&str], payload: &str) -> Result<String> {
        let binding = self.negotiate(offers, &self.required())?;
        if payload.len() > self.manifest.max_bytes {
            return Err("payload_too_large");
        }
        let thread = self.check(payload)?;
        let data: Value = serde_json::from_str(payload).map_err(|_| "invalid_json")?;
        let envelope = json!({"parent":PARENT,"profile":self.manifest.profile,"operation":self.manifest.operation,
            "requires":self.required(),"thread":thread,"binding":binding,"data":data});
        let wire=match binding{
            "mcp@2025-11-25"=>json!({"structuredContent":envelope,"content":[{"type":"text","text":envelope.to_string()}]}),
            "a2a@1.0"=>json!({"data":envelope}),
            _=>envelope,
        }.to_string();
        self.unpack(binding, &wire)?;
        Ok(wire)
    }

    pub fn unpack(&self, binding: &str, wire: &str) -> Result<String> {
        self.negotiate(&[binding], &self.required())?;
        if wire.len() > LIMIT {
            return Err("record_too_large");
        }
        let raw = match binding {
            "mcp@2025-11-25" => {
                let result: Mcp = parse(wire)?;
                let text = &result.content[0];
                let expected = parse::<Value>(result.structured_content.get())?.to_string();
                if text.r#type != "text" || text.text != expected {
                    return Err("conflicting_content");
                }
                result.structured_content.get()
            }
            "a2a@1.0" => parse::<Part>(wire)?.data.get(),
            _ => wire,
        };
        let e: Envelope = parse(raw)?;
        if e.parent != PARENT
            || e.profile != self.manifest.profile
            || e.operation != self.manifest.operation
            || e.binding != binding
            || e.requires != self.required()
        {
            return Err("envelope_mismatch");
        }
        if self.check(e.data.get())? != e.thread {
            return Err("thread_mismatch");
        }
        Ok(e.data.get().to_owned())
    }
}

pub fn aap_adapter() -> Adapter {
    Adapter {
        profile: "ayllu/aap/0.1",
        operation: "debate.decision",
        features: &["aap.tally"],
        max_bytes: 16384,
        validate: |payload| {
            ayllu_aap::validate(payload.as_bytes()).map_err(|_| "invalid_decision")?;
            let data: Value = serde_json::from_str(payload).map_err(|_| "invalid_json")?;
            Ok(data["thread"].as_str().ok_or("missing_thread")?.to_owned())
        },
    }
}

fn parse<'a, T: Deserialize<'a>>(s: &'a str) -> Result<T> {
    serde_json::from_str(s).map_err(|_| "invalid_record")
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Envelope<'a> {
    parent: String,
    profile: String,
    operation: String,
    binding: String,
    requires: Vec<String>,
    thread: String,
    #[serde(borrow)]
    data: &'a RawValue,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Part<'a> {
    #[serde(borrow)]
    data: &'a RawValue,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct Mcp<'a> {
    #[serde(borrow)]
    structured_content: &'a RawValue,
    content: [Text; 1],
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Text {
    r#type: String,
    text: String,
}

#[cfg(test)]
mod tests {
    use super::*;
    const DATA: &str = include_str!("../../aap/split.json");
    const MANIFEST: &str = include_str!("../aap.json");

    #[test]
    fn every_binding_round_trips() {
        let p = Profile::aap().unwrap();
        for binding in BINDINGS {
            let wire = p.pack(&[binding], DATA).unwrap();
            let decoded = p.unpack(binding, &wire).unwrap();
            assert_eq!(parse::<Value>(&decoded), parse::<Value>(DATA));
        }
    }
    #[test]
    fn no_implicit_downgrade() {
        let p = Profile::aap().unwrap();
        assert_eq!(p.pack(&["mcp@other"], DATA), Err("no_common_binding"));
        assert!(Profile::load(&MANIFEST.replace(PARENT, "ai-native/2"), aap_adapter()).is_err());
        assert!(Profile::load(&MANIFEST.replace("16384", "16385"), aap_adapter()).is_err());
        assert!(Profile::load(&MANIFEST.replace("aap.tally", "other"), aap_adapter()).is_err());
    }
    #[test]
    fn inherits_all_requirements() {
        let p = Profile::aap().unwrap();
        for incomplete in [
            ["thread", "report-only"],
            ["report-only", "aap.tally"],
            ["thread", "aap.tally"],
        ] {
            assert_eq!(
                p.negotiate(BINDINGS, &incomplete),
                Err("missing_capability")
            );
        }
        assert_eq!(
            p.negotiate(&["other", "a2a@1.0", "chaski-payload@1"], &p.required()),
            Ok("a2a@1.0")
        );
    }
    #[test]
    fn checked_on_both_sides() {
        let p = Profile::aap().unwrap();
        let b = "kafka-value@1";
        let wire = p.pack(&[b], DATA).unwrap();
        assert!(p.unpack("chaski-payload@1", &wire).is_err());
        for (key, value) in [
            ("thread", "changed"),
            ("parent", "unknown"),
            ("operation", "launch"),
        ] {
            let mut msg: Value = parse(&wire).unwrap();
            msg[key] = value.into();
            assert!(p.unpack(b, &msg.to_string()).is_err());
        }
        assert!(p.pack(&[b], &DATA.replace("false", "true")).is_err());
        assert!(p
            .unpack(b, &wire.replace("needs_review", "consensus"))
            .is_err());
        assert!(p
            .pack(
                &[b],
                &DATA.replace(
                    "\"verified\": false",
                    "\"verified\": true, \"verified\": false"
                )
            )
            .is_err());
    }
    #[test]
    fn disagreeing_mcp_representations() {
        let p = Profile::aap().unwrap();
        let b = "mcp@2025-11-25";
        let mut msg: Value = parse(&p.pack(&[b], DATA).unwrap()).unwrap();
        msg["content"][0]["text"] = "conflict".into();
        assert_eq!(p.unpack(b, &msg.to_string()), Err("conflicting_content"));
    }
    #[test]
    fn another_child_inherits_parent_without_aap() {
        let adapter = Adapter {
            profile: "example/1",
            operation: "note",
            features: &[],
            max_bytes: 500,
            validate: |input| {
                parse::<Value>(input)?["ref"]
                    .as_str()
                    .map(String::from)
                    .ok_or("missing_ref")
            },
        };
        let manifest = json!({"parent":PARENT,"profile":"example/1","operation":"note","requires":[],"max_bytes":500,"bindings":["a2a@1.0"]});
        let p = Profile::load(&manifest.to_string(), adapter).unwrap();
        assert_eq!(p.required(), REQUIRED);
        assert!(p.pack(&["a2a@1.0"], r#"{"ref":"t-1"}"#).is_ok());
        assert!(p.pack(&["a2a@1.0"], r#"{"ref":""}"#).is_err());
        assert!(p.pack(&["kafka-value@1"], r#"{"ref":"t-1"}"#).is_err());
    }
}
