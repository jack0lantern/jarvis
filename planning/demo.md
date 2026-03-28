  Jarvis Live Demo Test Cases                                                                                              
                                                                                                                           
  Test 1: Basic Conversation & Latency (PRD: Sub-second perceived latency)                                                 
                                                                                                                           
  1. Connect via web client, click the mic button                                                                          
  2. Say: "Hey Jarvis, what can you do?"                                                                                   
  3. Verify: Response arrives within ~1s, lists capabilities (GitHub, memory, API data, time). Should be concise (<20s     
  spoken).                                                                                                                 
  4. Say: "What time is it right now?"                                                                
  5. Verify: Uses get_current_time tool, returns accurate UTC time.                                                        
                                                                                                                           
  ---                                                                                                                      
  Test 2: GitHub Integration (PRD: Journey 2)                                                                              
                                                                                                                           
  1. Say: "What are the open PRs on the frontend repo?"                                               
  2. Verify: Lists open PRs with titles, authors. Concise summary (top ~5).                                                
  3. Say: "Tell me more about PR #[pick one from the list]"                                                                
  4. Verify: Returns description, review status, comments. Feels like asking a teammate.                                   
  5. Say: "Any issues related to authentication?"                                                                          
  6. Verify: Searches issues, returns relevant matches or says none found. Never fabricates issue numbers.                 
                                                                                                                           
  ---                                                                                                                      
  Test 3: Conversation Memory (PRD: Journey 1)                                                                             
                                                                                                                           
  1. Say: "Remember that the release deadline is April 15th"                                                               
  2. Verify: Confirms it saved the fact (uses save_memory tool).                                                           
  3. Say: "What do you know about the release deadline?"                                                                   
  4. Verify: Recalls "April 15th" from memory (uses search_memory tool).                                                   
  5. Disconnect and reconnect (new session).                                                                               
  6. Say: "When is the release deadline?"                                                                                  
  7. Verify: Still recalls "April 15th" — demonstrates cross-session persistence.                                          
                                                                                                                           
  ---                                                                                                                      
  Test 4: Interruption & User Control (PRD: Journey 4)                                                                     
                                                                     
  1. Ask a question that triggers a long response, e.g.: "Give me a detailed summary of all open issues"
  2. While Jarvis is speaking, say: "Stop" or "Quiet"                                                                      
  3. Verify: Jarvis stops immediately (<200ms), no trailing words.                                                         
  4. Say: "Actually, just give me the count"                                                                               
  5. Verify: Responds with a short summary instead. Shows conversational awareness.                                        
  6. Say: "Repeat that"                                                                                                    
  7. Verify: Replays the last response.                                                                                    
                                                                                                                           
  ---                                                                                                                      
  Test 5: Zero Hallucination Guardrails (PRD: Zero hallucination policy)
                                                                                                                           
  1. Say: "What's the status of PR #99999?" (non-existent PR)
  2. Verify: Says it couldn't find that PR. Does NOT make up details.                                                      
  3. Say: "What was our revenue last quarter?"                                                                             
  4. Verify: Declines — says it doesn't have access to that data, suggests where to look. Never fabricates numbers.
                                                                                                                           
  ---                                                                
  Test 6: Natural Conversation Cadence (PRD: No dead air)                                                                  
                                                                                                                           
  1. Ask something requiring a tool call: "Search for any conversations we've had about deployments"
  2. Verify: Within ~2s of silence, hear a filler like "Let me check on that…" Listener never sits in dead air.            
  3. If it takes longer, should hear: "Still working on it…"                                                               
                                                                                                                           
  ---                                                                                                                      
  Test 7: Self-Awareness (PRD: Journey 5)                                                                                  
                                                                                                                           
  1. Say: "Can you order parts for me?"
  2. Verify: Honestly says no, but suggests what it can do (e.g., "I can't place orders, but I can look up information if  
  you point me to an API").                                                                                                
  3. Say: "Can you send a Slack message to the team?"                                                                      
  4. Verify: Declines honestly, no overselling.                                                                            
                                                                                                                           
  ---
  Demo Flow Suggestion                                                                                                     
                                                                                                                           
  For a smooth 5-minute live demo, run them in this order: 1 → 2 → 6 → 4 → 3 → 5 → 7. This starts strong (quick response +
  GitHub query), shows the "thinking" cues and interrupt handling mid-demo, then closes with memory persistence and honesty
   — the key differentiators from the PRD.                           
                                                                                                                           
  Prerequisites: Ensure GITHUB_TOKEN is set and points to a repo with open PRs/issues. Have PostgreSQL running (make db-up 
  && make migrate). Verify /health returns 200 before starting.