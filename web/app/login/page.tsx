"use client";
import {useState, type FormEvent} from "react";
import {createBrowserClient} from "@supabase/ssr";
export default function Login(){
 const [email,setEmail]=useState("");const [password,setPassword]=useState("");const [error,setError]=useState("");const [busy,setBusy]=useState(false);
 const submit=async(e:FormEvent)=>{e.preventDefault();setBusy(true);setError("");const client=createBrowserClient(process.env.NEXT_PUBLIC_SUPABASE_URL!,process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);const {error}=await client.auth.signInWithPassword({email,password});if(error){setError(error.message);setBusy(false);}else window.location.href="/";};
 return <main className="shell" style={{maxWidth:480,paddingTop:"12vh"}}><div className="panel"><div className="eyebrow">VCP INTELLIGENCE / SECURE ACCESS</div><h1 style={{fontSize:30}}>Welcome back.</h1><p className="muted" style={{fontSize:12}}>Sign in with your authorised Supabase account.</p><form onSubmit={submit} style={{display:"grid",gap:12,marginTop:24}}><input required type="email" placeholder="Email" value={email} onChange={e=>setEmail(e.target.value)} style={field}/><input required type="password" placeholder="Password" value={password} onChange={e=>setPassword(e.target.value)} style={field}/><button disabled={busy} style={button}>{busy?"Signing in…":"Sign in"}</button>{error&&<p style={{color:"#f28ba8",fontSize:12}}>{error}</p>}</form></div></main>;
}
const field={width:"100%",padding:14,borderRadius:9,border:"1px solid #34364e",background:"#0d0f1a",color:"white"};const button={padding:14,border:0,borderRadius:9,background:"#7845e8",color:"white",fontWeight:800,cursor:"pointer"};
