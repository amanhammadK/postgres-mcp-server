import { OpenAI } from "openai";

export async function generateChartConfig(prompt: string, data: any): Promise<any> {
    if (!process.env.OPENAI_API_KEY) {
        throw new Error("OPENAI_API_KEY environment variable is missing.");
    }

    const openai = new OpenAI({ apiKey: process.env.OPENAI_API_KEY });
    const systemPrompt = `You are an expert Data Visualization engineer. 
Your task is to return a raw JSON object representing a valid Chart.js configuration based on the user's prompt and data.
Do not include any markdown formatting, backticks, or explanations. Output ONLY valid JSON.`;

    const userContent = `Prompt: ${prompt}\n\nData: ${JSON.stringify(data)}`;

    const response = await openai.chat.completions.create({
        model: "gpt-4o-mini",
        messages: [
            { role: "system", content: systemPrompt },
            { role: "user", content: userContent }
        ],
        response_format: { type: "json_object" },
        temperature: 0.1
    });

    const configString = response.choices[0].message.content || "{}";
    return JSON.parse(configString);
}
