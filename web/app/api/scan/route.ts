import {NextResponse} from "next/server";
import {createSupabaseServerClient} from "../../../lib/supabase/server";
export async function POST(){
 const db=await createSupabaseServerClient();const {data:{user}}=await db.auth.getUser();
 if(!user)return NextResponse.json({error:"Unauthorised"},{status:401});
 const admins=(process.env.ADMIN_EMAILS??"").split(",").map(x=>x.trim().toLowerCase()).filter(Boolean);
 if(!user.email||!admins.includes(user.email.toLowerCase()))return NextResponse.json({error:"Admin access required"},{status:403});
 const token=process.env.GITHUB_ACTIONS_TOKEN,owner=process.env.GITHUB_OWNER,repo=process.env.GITHUB_REPO;
 if(!token||!owner||!repo)return NextResponse.json({error:"Manual execution is not configured on the server."},{status:503});
 const url=`https://api.github.com/repos/${owner}/${repo}/actions/workflows/daily-vcp.yml/dispatches`;
 const response=await fetch(url,{method:"POST",headers:{Authorization:`Bearer ${token}`,Accept:"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28","Content-Type":"application/json"},body:JSON.stringify({ref:process.env.GITHUB_REF??"main",inputs:{refresh_universe:"true"}}),cache:"no-store"});
 if(!response.ok)return NextResponse.json({error:`GitHub dispatch failed (${response.status}). Check repository access and workflow permissions.`},{status:502});
 return NextResponse.json({queued:true,message:"Manual scan workflow dispatched. Check GitHub Actions for execution status."});
}
