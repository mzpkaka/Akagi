package com.epsilon.reviewer;

import com.epsilon.agent.observe.Observation;
import com.epsilon.agent.observe.ObservationBatch;
import com.epsilon.agent.observe.ObservationWriter;
import com.epsilon.agent.policy.Evaluation;
import com.epsilon.agent.policy.Policy;
import com.epsilon.agent.policy.PolicyOptions;
import com.epsilon.mahjong.action.Action;
import com.epsilon.mahjong.action.Meld;
import com.epsilon.mahjong.client.Decider;
import com.epsilon.mahjong.client.LiveTable;
import com.epsilon.mahjong.engine.Decisions;
import com.epsilon.mahjong.engine.TurnEvent;
import com.epsilon.mahjong.rules.RoundStart;
import com.epsilon.mahjong.rules.Variant;
import com.epsilon.mahjong.tile.Face;
import com.epsilon.mahjong.tile.TileSet;
import com.epsilon.mahjong.tile.Tiles;
import com.epsilon.prism.play.PrismFamily;
import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.EnumMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Local-only MJAI observer for Akagi. It reuses Epsilon's public LiveTable API,
 * which deliberately stores only this seat's concealed hand.
 */
public final class AkagiMjaiBridge3p {
  private static final int INITIAL_LONGS = 1024;

  private final Map<Variant, CompletableFuture<Policy>> policies = new EnumMap<>(Variant.class);
  private final Map<Variant, String> modelPaths = new EnumMap<>(Variant.class);
  private final ExecutorService loader = Executors.newSingleThreadExecutor(r -> {
    Thread thread = new Thread(r, "epsilon-policy-loader");
    thread.setDaemon(true);
    return thread;
  });

  private int seat = initialSeat();
  private Variant variant;
  private LiveTable live;
  private boolean ended;
  private String device = "cpu";

  private AkagiMjaiBridge3p() {
    readSettings();
  }

  public static void main(String[] args) throws Exception {
    java.io.PrintStream protocolOut = System.out;
    System.setOut(System.err); // Route ordinary System.out diagnostics to stderr; protocolOut stays dedicated.
    AkagiMjaiBridge3p bridge = new AkagiMjaiBridge3p();
    try (BufferedReader input = new BufferedReader(
        new InputStreamReader(System.in, StandardCharsets.UTF_8))) {
      String line;
      while ((line = input.readLine()) != null) {
        if (line.isBlank()) continue;
        JsonObject reply;
        try {
          JsonArray batch = JsonParser.parseString(line).getAsJsonArray();
          for (JsonElement event : batch) bridge.apply(event.getAsJsonObject());
          reply = bridge.suggestion();
        } catch (Throwable failure) {
          System.err.println("[epsilon] " + failure.getClass().getSimpleName() + ": " + failure.getMessage());
          bridge.live = null;
          reply = none();
        }
        protocolOut.println(reply);
        protocolOut.flush();
        if (bridge.ended) break;
      }
    } finally {
      bridge.close();
    }
  }

  private void readSettings() {
    discoverModel(Variant.TENHOU_3P, Path.of("models", "epsilon", "models", "3p"));
    String configPath = System.getenv("AKAGI_BOT_CONFIG");
    if (configPath == null || configPath.isBlank()) return;
    try {
      JsonObject config = JsonParser.parseString(Files.readString(Path.of(configPath))).getAsJsonObject();
      readModel(config, Variant.TENHOU_3P, "epsilon_model_3p");
      if (config.has("epsilon_device")) {
        String configured = config.get("epsilon_device").getAsString().trim();
        if (!configured.isEmpty()) device = configured;
      }
    } catch (Exception failure) {
      System.err.println("[epsilon] cannot read Akagi settings: " + failure.getMessage());
    }
  }

  private void discoverModel(Variant variant, Path candidate) {
    if (Files.isRegularFile(candidate.resolve("policy.json"))
        && Files.isRegularFile(candidate.resolve("m0").resolve("model.json"))) {
      modelPaths.put(variant, candidate.toString());
    }
  }

  private void readModel(JsonObject config, Variant variant, String key) {
    if (config.has(key) && !config.get(key).isJsonNull()) {
      String value = config.get(key).getAsString().trim();
      if (!value.isEmpty()) modelPaths.put(variant, value);
    }
  }

  private static int initialSeat() {
    String env = System.getenv("AKAGI_PLAYER_ID");
    if (env != null) {
      try { return Integer.parseInt(env); } catch (NumberFormatException ignored) {}
    }
    if (System.getProperty("akagi.playerId") != null) {
      try { return Integer.parseInt(System.getProperty("akagi.playerId")); }
      catch (NumberFormatException ignored) {}
    }
    return 0;
  }

  private void apply(JsonObject event) throws Exception {
    String type = event.get("type").getAsString();
    switch (type) {
      case "start_game" -> {
        if (event.has("id")) seat = event.get("id").getAsInt();
        if (event.has("num_players")) {
          int players = event.get("num_players").getAsInt();
          if (players != 3) throw new IllegalArgumentException("The 3P Epsilon bridge only supports 3-player games");
          variant = Variant.TENHOU_3P;
        }
      }
      case "start_kyoku" -> startRound(event);
      case "tsumo" -> {
        requireLive();
        int actor = event.get("actor").getAsInt();
        live.draw(actor, actor == seat ? free(Face.parse(event.get("pai").getAsString())) : TurnEvent.NONE);
      }
      case "dahai" -> {
        requireLive();
        live.discard(
            event.get("actor").getAsInt(),
            representative(Face.parse(event.get("pai").getAsString())),
            event.get("tsumogiri").getAsBoolean());
      }
      case "chi", "pon", "daiminkan" -> call(event, Meld.Type.valueOf(type.toUpperCase(Locale.ROOT)));
      case "ankan" -> {
        requireLive();
        JsonArray consumed = event.getAsJsonArray("consumed");
        live.closedKan(event.get("actor").getAsInt(), Face.parse(consumed.get(0).getAsString()).kind());
      }
      case "kakan" -> {
        requireLive();
        live.addedKan(event.get("actor").getAsInt(), Face.parse(event.get("pai").getAsString()).kind());
      }
      case "kita" -> {
        requireLive();
        int actor = event.get("actor").getAsInt();
        String pai = event.has("pai") && !event.get("pai").isJsonNull()
            ? event.get("pai").getAsString() : "N";
        live.nuki(actor, actor == seat ? held(Face.parse(pai)) : TurnEvent.NONE);
      }
      case "dora" -> {
        requireLive();
        live.dora(representative(Face.parse(event.get("dora_marker").getAsString())));
      }
      case "reach" -> {
        requireLive();
        live.declareRiichi(event.get("actor").getAsInt());
      }
      case "reach_accepted" -> {
        requireLive();
        live.acceptRiichi(event.get("actor").getAsInt());
      }
      case "end_game" -> ended = true;
      default -> { /* hora, ryukyoku and end_kyoku are closed by the next start_kyoku. */ }
    }
  }

  private void startRound(JsonObject event) {
    JsonArray hands = event.getAsJsonArray("tehais");
    JsonArray scoresJson = event.getAsJsonArray("scores");
    if (variant == null) {
      variant = Variant.TENHOU_3P;
    }
    if (hands.size() != variant.seats() || scoresJson.size() != variant.seats()) {
      throw new IllegalArgumentException("MJAI seat count does not match " + variant);
    }
    if (seat < 0 || seat >= variant.seats()) {
      throw new IllegalArgumentException("Player seat " + seat + " is outside " + variant);
    }
    int[] scores = integers(scoresJson);
    int wind = Face.parse(event.get("bakaze").getAsString()).kind() - Tiles.TON;
    int round = wind * variant.seats() + event.get("kyoku").getAsInt() - 1;
    RoundStart start = new RoundStart(
        variant, round, event.get("honba").getAsInt(), event.get("kyotaku").getAsInt(), scores);
    if (event.has("oya") && event.get("oya").getAsInt() != variant.dealer(round)) {
      throw new IllegalArgumentException("MJAI dealer does not match round " + round);
    }
    List<Face> faces = faces(hands.get(seat).getAsJsonArray());
    if (faces.size() != Variant.HAND) {
      throw new IllegalArgumentException("Expected 13 tiles in own starting hand, got " + faces.size());
    }
    int[] ownHand = new int[faces.size()];
    boolean[] dealt = new boolean[Tiles.PHYSICAL_IDS];
    for (int i = 0; i < ownHand.length; i++) {
      ownHand[i] = copy(faces.get(i), tile -> dealt[tile], variant.tiles());
      dealt[ownHand[i]] = true;
    }
    if (live == null) {
      Decider unused = (view, decisions, slot) -> 0;
      live = new LiveTable(variant, seat, unused);
    }
    live.startRound(start, ownHand, representative(Face.parse(event.get("dora_marker").getAsString())));
    loadPolicyAsync(variant);
  }

  private void call(JsonObject event, Meld.Type type) {
    requireLive();
    int actor = event.get("actor").getAsInt();
    int target = event.get("target").getAsInt();
    Meld meld = Meld.call(
        type,
        Meld.RelativeSource.of(actor, target, variant.seats()),
        Face.parse(event.get("pai").getAsString()),
        faces(event.getAsJsonArray("consumed")));
    live.call(actor, meld.id());
  }

  private void requireLive() {
    if (live == null) throw new IllegalStateException("MJAI event arrived before start_kyoku");
  }

  private void loadPolicyAsync(Variant selected) {
    if (policies.containsKey(selected) || !modelPaths.containsKey(selected)) return;
    Path checkpoint = Path.of(modelPaths.get(selected));
    if (!Files.exists(checkpoint)) {
      System.err.println("[epsilon] model path does not exist: " + checkpoint);
      return;
    }
    policies.put(selected, CompletableFuture.supplyAsync(() -> {
      try {
        PolicyOptions options = PolicyOptions.defaults().onDevice(device);
        Policy policy = new PrismFamily().open(checkpoint, selected, options, null);
        System.err.println("[epsilon] loaded PRISM " + selected + " from " + checkpoint);
        return policy;
      } catch (Exception failure) {
        throw new IllegalStateException("cannot load PRISM " + selected + ": " + failure.getMessage(), failure);
      }
    }, loader));
  }

  private JsonObject suggestion() {
    if (ended || live == null || live.decisions().size() == 0) return none();
    CompletableFuture<Policy> pending = policies.get(variant);
    if (pending == null || !pending.isDone()) return none();
    if (pending.isCompletedExceptionally()) {
      try { pending.join(); }
      catch (Exception failure) { System.err.println("[epsilon] model load failed: " + failure.getMessage()); }
      return none();
    }
    try {
      Policy policy = pending.getNow(null);
      if (policy == null) return none();
      Decisions decisions = live.decisions();
      ObservationWriter writer = new ObservationWriter(variant);
      ObservationBatch batch = new ObservationBatch(variant, INITIAL_LONGS);
      Observation observation = new Observation(variant);
      int index = writer.capture(live.view(), decisions, 0, batch);
      Evaluation evaluation = policy.evaluate(observation.bind(batch, index));
      int best = evaluation.greedy();
      int code = decisions.legal(0, best);
      return format(code, evaluation, best);
    } catch (Exception failure) {
      System.err.println("[epsilon] inference failed: " + failure.getMessage());
      return none();
    }
  }

  private JsonObject format(int code, Evaluation evaluation, int index) {
    Action action = Action.of(code);
    String type = wireType(action.type());
    JsonObject response = new JsonObject();
    response.addProperty("type", type);
    JsonObject show = new JsonObject();
    show.addProperty("title", "Epsilon-Prism v2 · Top 1");
    JsonArray items = new JsonArray();
    JsonObject item = new JsonObject();
    item.addProperty("label", label(action));
    item.addProperty("value", String.format(Locale.ROOT, "%.1f%%", evaluation.probabilities()[index] * 100.0));
    item.addProperty("prob", evaluation.probabilities()[index]);
    item.addProperty("type", type);
    if (action.type() == Action.Type.CHI || action.type() == Action.Type.PON
        || action.type() == Action.Type.DAIMINKAN || action.type() == Action.Type.RON_AGARI) {
      int target = live.view().last().seat();
      item.addProperty("target", target);
      response.addProperty("target", target);
    }
    JsonArray pais = tilesFor(action, code);
    if (!pais.isEmpty()) item.add("pais", pais);
    int[] values = new int[4];
    int count = live.tiles(code, values);
    if (count > 0 && (action.type() == Action.Type.CHI || action.type() == Action.Type.PON
        || action.type() == Action.Type.DAIMINKAN)) {
      JsonArray consumed = new JsonArray();
      for (int i = 0; i < count; i++) consumed.add(face(values[i]));
      item.add("consumed", consumed);
    }
    items.add(item);
    show.add("items", items);
    response.add("meta", new JsonObject());
    response.getAsJsonObject("meta").add("show", show);
    return response;
  }

  private JsonArray tilesFor(Action action, int code) {
    JsonArray result = new JsonArray();
    int[] physical = new int[4];
    int count = live.tiles(code, physical);
    switch (action.type()) {
      case DAHAI, RIICHI_DAHAI, ANKAN, KAKAN, NUKI -> {
        for (int i = 0; i < count; i++) result.add(face(physical[i]));
      }
      case CHI, PON, DAIMINKAN -> {
        TurnEvent last = live.view().last();
        if (last.kind() == TurnEvent.Kind.DISCARD) result.add(Face.of(last.tile(), last.red()).mjai());
        for (int i = 0; i < count; i++) result.add(face(physical[i]));
      }
      case RON_AGARI -> {
        TurnEvent last = live.view().last();
        if (last.kind() != TurnEvent.Kind.NONE) result.add(Face.of(last.tile(), last.red()).mjai());
      }
      case TSUMO_AGARI -> {
        TurnEvent last = live.view().last();
        if (last.kind() == TurnEvent.Kind.DRAW) result.add(Face.of(last.tile(), last.red()).mjai());
      }
      default -> {}
    }
    return result;
  }

  private String label(Action action) {
    return switch (action.type()) {
      case DAHAI -> "Discard " + Face.of(action.tile(), action.selection().red()).mjai();
      case RIICHI_DAHAI -> "Riichi · discard " + Face.of(action.tile(), action.selection().red()).mjai();
      case TSUMO_AGARI -> "Tsumo";
      case RON_AGARI -> "Ron";
      case CHI -> "Chi " + Face.of(action.base(), false).mjai() + "…";
      case PON -> "Pon " + Face.of(action.tile(), action.selection().red()).mjai();
      case DAIMINKAN -> "Open kan " + Face.of(action.tile(), false).mjai();
      case ANKAN -> "Closed kan " + Face.of(action.tile(), false).mjai();
      case KAKAN -> "Added kan " + Face.of(action.tile(), false).mjai();
      case NUKI -> "Kita North";
      case PASS -> "Pass";
      case KYUSHU_KYUHAI -> "Nine terminals";
    };
  }

  private String wireType(Action.Type type) {
    return switch (type) {
      case DAHAI -> "dahai";
      case RIICHI_DAHAI -> "reach_dahai";
      case TSUMO_AGARI, RON_AGARI -> "hora";
      case CHI -> "chi";
      case PON -> "pon";
      case DAIMINKAN -> "daiminkan";
      case ANKAN -> "ankan";
      case KAKAN -> "kakan";
      case NUKI -> "kita";
      case PASS -> "none";
      case KYUSHU_KYUHAI -> "ryukyoku";
    };
  }

  private String face(int physical) {
    return Face.of(Tiles.kind(physical), variant.tiles().red(physical)).mjai();
  }

  private int free(Face face) {
    return copy(face, tile -> live.view().holds(tile), variant.tiles());
  }

  private int held(Face face) {
    return copy(face, tile -> !live.view().holds(tile), variant.tiles());
  }

  private int representative(Face face) {
    return copy(face, tile -> false, variant.tiles());
  }

  private static int copy(Face face, java.util.function.IntPredicate taken, TileSet set) {
    for (int copy = 0; copy < Tiles.COPIES; copy++) {
      int tile = Tiles.physicalId(face.kind(), copy);
      if (set.contains(tile) && set.red(tile) == face.red() && !taken.test(tile)) return tile;
    }
    throw new IllegalArgumentException("No copy of " + face.mjai() + " is available");
  }

  private static List<Face> faces(JsonArray names) {
    List<Face> result = new ArrayList<>();
    for (JsonElement name : names) result.add(Face.parse(name.getAsString()));
    return result;
  }

  private static int[] integers(JsonArray values) {
    int[] result = new int[values.size()];
    for (int i = 0; i < result.length; i++) result[i] = values.get(i).getAsInt();
    return result;
  }

  private static JsonObject none() {
    JsonObject result = new JsonObject();
    result.addProperty("type", "none");
    return result;
  }

  private void close() {
    for (CompletableFuture<Policy> future : policies.values()) {
      if (future.isDone() && !future.isCompletedExceptionally()) {
        Policy policy = future.getNow(null);
        if (policy != null) policy.close();
      } else {
        future.cancel(true);
      }
    }
    loader.shutdownNow();
  }
}
