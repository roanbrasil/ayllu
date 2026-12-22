package main

import (
	"encoding/json"
	"os"
	"strings"
)

func main() {
	var r struct {
		ID       string
		Stage    string
		Artifact string
		Payload  struct{ Source string }
	}
	if err := json.NewDecoder(os.Stdin).Decode(&r); err != nil {
		panic(err)
	}
	out := map[string]any{"id": r.ID}
	switch r.Stage {
	case "bid":
		out["decision"] = "bid"
		out["confidence"] = 0.90
	case "execute":
		if len(os.Args) > 1 && os.Args[1] == "simulate-rejection" {
			out["artifact"] = r.Payload.Source
			break
		}
		out["artifact"] = strings.Replace(r.Payload.Source, " > limit", " >= limit", 1)
	case "review":
		if strings.Contains(r.Artifact, ">= limit") {
			out["comment"] = "Boundary is inclusive."
		} else {
			out["comment"] = "Check equality."
		}
	}
	json.NewEncoder(os.Stdout).Encode(out)
}
