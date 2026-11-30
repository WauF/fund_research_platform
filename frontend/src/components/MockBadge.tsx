// Header badge: the features that use mock data (SPEC-0004, REQ-05). A wrong configuration
// shows here as a red message that names the variable and the value (REQ-03).
import { ConfigError, mockedFeatures, type Feature } from "@/lib/data";

async function readFeatures(): Promise<{ features: Feature[] } | { error: string }> {
  try {
    return { features: await mockedFeatures() };
  } catch (error) {
    if (error instanceof ConfigError) return { error: error.message };
    throw error;
  }
}

export async function MockBadge() {
  const result = await readFeatures();
  if ("error" in result) {
    return (
      <span role="alert" className="rounded-md bg-red-100 px-2 py-1 text-xs font-semibold text-red-800 ring-1 ring-inset ring-red-600/30">
        Yapılandırma hatası: {result.error}
      </span>
    );
  }
  if (result.features.length === 0) return null;
  return (
    <span
      title="Bu özellikler backend yerine frontend içindeki örnek verileri kullanıyor."
      className="rounded-md bg-fuchsia-100 px-2 py-1 font-mono text-xs font-semibold text-fuchsia-800 ring-1 ring-inset ring-fuchsia-600/30"
    >
      MOCK: {result.features.join(", ")}
    </span>
  );
}
