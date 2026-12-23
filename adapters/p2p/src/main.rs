//! A loopback-only Ayllu peer. Standard I/O carries one JSON value per line.
use futures::StreamExt;
use libp2p::{
    gossipsub as gossip, identify, kad, noise,
    swarm::{NetworkBehaviour, SwarmEvent},
    tcp, yamux, Multiaddr, StreamProtocol, SwarmBuilder,
};
use serde_json::{json, Value};
use std::{error::Error, time::Duration};
use tokio::io::{AsyncBufReadExt, BufReader};

#[derive(NetworkBehaviour)]
struct Network {
    chat: gossip::Behaviour,
    directory: kad::Behaviour<kad::store::MemoryStore>,
    identify: identify::Behaviour,
}

fn local(addr: &Multiaddr) -> bool {
    use libp2p::multiaddr::Protocol;
    let mut parts = addr.iter();
    matches!(parts.next(), Some(Protocol::Ip4(ip)) if ip.is_loopback())
        && matches!(parts.next(), Some(Protocol::Tcp(_)))
        && matches!(parts.next(), None | Some(Protocol::P2p(_)))
        && parts.next().is_none()
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<(), Box<dyn Error>> {
    let mut args = std::env::args().skip(1);
    let room = args.next().ok_or("Pass a room")?;
    let limit: usize = args.next().ok_or("Pass a byte limit")?.parse()?;
    if !(1024..=1048576).contains(&limit) {
        return Err("Invalid message limit".into());
    }
    let seeds = args
        .map(|arg| arg.parse::<Multiaddr>())
        .collect::<Result<Vec<_>, _>>()?;
    if !seeds.iter().all(local) {
        return Err("Use loopback TCP seeds".into());
    }
    let topic = gossip::IdentTopic::new(format!("ayllu/1/{room}"));
    let config = gossip::ConfigBuilder::default()
        .protocol_id("/meshsub/1.1.0", gossip::Version::V1_1)
        .validation_mode(gossip::ValidationMode::Strict)
        .max_transmit_size(limit + 2048)
        .heartbeat_interval(Duration::from_secs(1))
        .build()?;
    let mut swarm = SwarmBuilder::with_new_identity()
        .with_tokio()
        .with_tcp(
            tcp::Config::default().nodelay(true),
            noise::Config::new,
            yamux::Config::default,
        )?
        .with_behaviour(|key| {
            let id = key.public().to_peer_id();
            let mut directory = kad::Behaviour::with_config(
                id,
                kad::store::MemoryStore::new(id),
                kad::Config::new(StreamProtocol::new("/ayllu/kad/1.0.0")),
            );
            directory.set_mode(Some(kad::Mode::Server));
            Ok(Network {
                chat: gossip::Behaviour::new(
                    gossip::MessageAuthenticity::Signed(key.clone()),
                    config,
                )?,
                directory,
                identify: identify::Behaviour::new(identify::Config::new(
                    "/ayllu/1".into(),
                    key.public(),
                )),
            })
        })?
        .with_swarm_config(|c| c.with_idle_connection_timeout(Duration::from_secs(90)))
        .build();
    swarm.behaviour_mut().chat.subscribe(&topic)?;
    swarm.listen_on("/ip4/127.0.0.1/tcp/0".parse()?)?;
    for seed in &seeds {
        swarm.dial(seed.clone())?;
    }
    let mut lines = BufReader::new(tokio::io::stdin()).lines();
    let mut retry = tokio::time::interval(Duration::from_secs(12));
    retry.tick().await;
    loop {
        tokio::select! {
            line=lines.next_line()=>{
                let Some(line)=line? else {break};
                let value:Value=serde_json::from_str(&line)?;
                let reply=if line.len()>limit {Err("oversize".to_string())}
                    else {swarm.behaviour_mut().chat.publish(topic.clone(),line.into_bytes()).map(|_|()).map_err(|e|e.to_string())};
                println!("{}",json!({"ack":value["id"],"error":reply.err()}));
            }
            _=retry.tick()=>{
                if swarm.connected_peers().next().is_none(){
                    for seed in &seeds {let _=swarm.dial(seed.clone());}
                }
            }
            event=swarm.select_next_some()=>match event {
                SwarmEvent::ConnectionClosed{peer_id,num_established:0,..}=>println!("{}",json!({"left":peer_id.to_string()})),
                SwarmEvent::NewListenAddr{address,..}=>println!("{}",json!({"listen":format!("{address}/p2p/{}",swarm.local_peer_id())})),
                SwarmEvent::Behaviour(NetworkEvent::Identify(identify::Event::Received{peer_id,info,..}))=>{
                    for addr in info.listen_addrs.into_iter().filter(local) {
                        swarm.behaviour_mut().directory.add_address(&peer_id,addr);
                    }
                    let _=swarm.behaviour_mut().directory.bootstrap();
                }
                SwarmEvent::Behaviour(NetworkEvent::Directory(kad::Event::RoutingUpdated{peer,addresses,..}))=>{
                    if !swarm.is_connected(&peer) {
                        if let Some(addr)=addresses.iter().find(|a|local(a)) {
                            let _=swarm.dial(addr.clone());
                        }
                    }
                    println!("{}",json!({"discovered":peer.to_string()}));
                }
                SwarmEvent::Behaviour(NetworkEvent::Chat(gossip::Event::Subscribed{peer_id,topic:t})) if t==topic.hash()=>{
                    println!("{}",json!({"subscribed":peer_id.to_string()}));
                }
                SwarmEvent::Behaviour(NetworkEvent::Chat(gossip::Event::Message{message,..})) if message.topic==topic.hash() && message.data.len()<=limit=>{
                    if let (Some(source),Ok(event))=(message.source,serde_json::from_slice::<Value>(&message.data)){
                        println!("{}",json!({"source":source.to_string(),"event":event}));
                    }
                }
                _=>{}
            }
        }
    }
    Ok(())
}
