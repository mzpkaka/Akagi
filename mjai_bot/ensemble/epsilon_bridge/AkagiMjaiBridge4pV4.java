package com.epsilon.reviewer;

import com.epsilon.agent.observe.Observation;
import com.epsilon.agent.observe.ObservationBatch;
import com.epsilon.agent.observe.ObservationWriter;
import com.epsilon.agent.policy.Evaluation;
import com.epsilon.agent.policy.ModelFamily;
import com.epsilon.agent.policy.Policy;
import com.epsilon.agent.policy.PolicyOptions;
import com.epsilon.agent.policy.Series;
import com.epsilon.agent.runtime.Kernels;
import com.epsilon.agent.runtime.Precision;
import com.epsilon.mahjong.action.Action;
import com.epsilon.mahjong.action.Meld;
import com.epsilon.mahjong.client.LiveTable;
import com.epsilon.mahjong.engine.Decisions;
import com.epsilon.mahjong.engine.TurnEvent;
import com.epsilon.mahjong.rules.RoundStart;
import com.epsilon.mahjong.rules.Variant;
import com.epsilon.mahjong.tile.Face;
import com.epsilon.mahjong.tile.Tiles;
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
import java.util.List;
import java.util.Locale;

public final class AkagiMjaiBridge4pV4 {
  private static final Variant VARIANT = Variant.TENHOU_4P;

  private final boolean[][] used = new boolean[Tiles.KINDS][Tiles.COPIES];
  private final ObservationWriter writer = new ObservationWriter(VARIANT);
  private final ObservationBatch batch = new ObservationBatch(VARIANT, 4096);
  private final Observation observation = new Observation(VARIANT);

  private int seat = 0;
  private LiveTable table;
  private Policy policy;
  private String modelName = "balance";
  private boolean ended;

  public static void main(String[] args) throws Exception {
    AkagiMjaiBridge4pV4 bridge = new AkagiMjaiBridge4pV4();
    try (BufferedReader reader =
        new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8))) {
      String line;
      while ((line = reader.readLine()) != null) {
        if (line.isBlank()) continue;
        JsonObject response;
        try {
          response = bridge.process(JsonParser.parseString(line).getAsJsonArray());
        } catch (Throwable failure) {
          System.err.println("[epsilon-4p-v4] " + failure);
          response = none();
        }
        System.out.println(response);
        System.out.flush();
      }
    } finally {
      bridge.close();
    }
  }

  private JsonObject process(JsonArray events) throws Exception {
    if (ended) return none();

    for (JsonElement element : events) {
      JsonObject event = element.getAsJsonObject();
      String type = string(event, "type", "");
      traceState("BEFORE", type, event);
      switch (type) {
        case "start_game" -> {
          if (event.has("id") && !event.get("id").isJsonNull()) {
            seat = event.get("id").getAsInt();
          }
        }
        case "start_kyoku" -> startRound(event);
        case "tsumo" -> draw(event);
        case "dahai" -> discard(event);
        case "reach" -> table.declareRiichi(integer(event, "actor", seat));
        case "reach_accepted" -> table.acceptRiichi(integer(event, "actor", seat));
        case "dora" -> table.dora(allocate(Face.parse(string(event, "dora_marker", ""))));
        case "chi" -> call(event, Meld.Type.CHI);
        case "pon" -> call(event, Meld.Type.PON);
        case "daiminkan" -> call(event, Meld.Type.DAIMINKAN);
        case "ankan" -> closedKan(event);
        case "kakan" -> addedKan(event);
        case "end_game" -> ended = true;
        default -> {
          // Round-end and informational MJAI events do not alter this live table.
        }
      }
      traceState("AFTER", type, event);
    }

    if (ended || table == null) return none();
    return recommend();
  }

  private void traceState(String phase, String type, JsonObject event) {
    if (table == null) {
      System.err.printf(
          Locale.ROOT,
          "[epsilon-4p-v4][state] %s type=%s table=null%n",
          phase, type);
      return;
    }

    var view = table.view();
    int white = Face.parse("C").kind();
    int man5 = Face.parse("5m").kind();

    String actor = event.has("actor") ? event.get("actor").toString() : "-";
    String pai = event.has("pai") ? event.get("pai").toString() : "-";

    System.err.printf(
        Locale.ROOT,
        "[epsilon-4p-v4][state] %s type=%s actor=%s pai=%s seat=%d current=%d C=%d 5m=%d melds=%d last=%s%n",
        phase, type, actor, pai, seat, view.current(),
        view.count(white), view.count(man5), view.meldCount(seat), view.last());
  }
  private void startRound(JsonObject event) {
    if (seat < 0 || seat >= VARIANT.seats()) {
      throw new IllegalArgumentException("Invalid player seat: " + seat);
    }

    for (int kind = 0; kind < used.length; kind++) {
      java.util.Arrays.fill(used[kind], false);
    }

    JsonArray hands = event.getAsJsonArray("tehais");
    JsonArray ownHand = hands.get(seat).getAsJsonArray();
    if (ownHand.size() != 13) {
      throw new IllegalArgumentException("Expected 13 own starting tiles, got " + ownHand.size());
    }

    int[] hand = new int[13];
    for (int i = 0; i < hand.length; i++) {
      hand[i] = allocate(Face.parse(ownHand.get(i).getAsString()));
    }

    int[] scores = new int[4];
    JsonArray scoreArray = event.getAsJsonArray("scores");
    for (int i = 0; i < scores.length; i++) scores[i] = scoreArray.get(i).getAsInt();

    String wind = string(event, "bakaze", "E");
    int windIndex = switch (wind) {
      case "E" -> 0;
      case "S" -> 1;
      case "W" -> 2;
      case "N" -> 3;
      default -> throw new IllegalArgumentException("Unknown round wind: " + wind);
    };
    int kyoku = integer(event, "kyoku", 1);
    int round = windIndex * 4 + kyoku - 1;

    RoundStart start = new RoundStart(
        VARIANT,
        round,
        integer(event, "honba", 0),
        integer(event, "kyotaku", 0),
        scores);

    int indicator = allocate(Face.parse(string(event, "dora_marker", "")));
    table = new LiveTable(VARIANT, seat, (view, decisions, slot) -> 0);
    table.startRound(start, hand, indicator);
  }

  private void draw(JsonObject event) {
    if (table == null) return;
    int actor = integer(event, "actor", -1);
    int tile = TurnEvent.NONE;
    if (actor == seat) {
      tile = allocate(Face.parse(string(event, "pai", "")));
    }
    table.draw(actor, tile);
  }

  private void discard(JsonObject event) {
    if (table == null) return;
    int actor = integer(event, "actor", -1);
    Face face = Face.parse(string(event, "pai", ""));
    int tile = actor == seat ? ownPhysical(face) : allocate(face);
    table.discard(actor, tile, bool(event, "tsumogiri", false));
  }

  private void call(JsonObject event, Meld.Type type) {
    if (table == null) return;
    int actor = integer(event, "actor", -1);
    int target = integer(event, "target", -1);
    Face called = Face.parse(string(event, "pai", ""));
    JsonArray consumedJson = event.getAsJsonArray("consumed");
    List<Face> consumed = new ArrayList<>();
    for (JsonElement item : consumedJson) {
      Face face = Face.parse(item.getAsString());
      consumed.add(face);
      // Opponents' concealed tiles become publicly known when they call.
      // Our own tiles are already tracked from the starting hand and draws.
      if (actor != seat) allocate(face);
    }

    Meld.RelativeSource source = Meld.RelativeSource.of(actor, target, 4);
    Meld meld = Meld.call(type, source, called, consumed);
    table.call(actor, meld.id());
  }

  private void closedKan(JsonObject event) {
    if (table == null) return;
    int actor = integer(event, "actor", -1);
    int kind;
    if (event.has("pai") && !event.get("pai").isJsonNull()) {
      kind = Face.parse(event.get("pai").getAsString()).kind();
    } else {
      JsonArray consumed = event.getAsJsonArray("consumed");
      kind = Face.parse(consumed.get(0).getAsString()).kind();
    }
    if (actor != seat) {
      JsonArray consumed = event.getAsJsonArray("consumed");
      for (JsonElement item : consumed) allocate(Face.parse(item.getAsString()));
    }
    table.closedKan(actor, kind);
  }

  private void addedKan(JsonObject event) {
    if (table == null) return;
    int actor = integer(event, "actor", -1);
    Face added = Face.parse(string(event, "pai", ""));
    int kind = added.kind();
    // The added tile is newly revealed only for an opponent.
    if (actor != seat) allocate(added);
    table.addedKan(actor, kind);
  }

  private int allocate(Face face) {
    int kind = face.kind();
    if (face.red()) {
      int copy = Tiles.RED_COPY;
      if (used[kind][copy]) {
        throw new IllegalStateException("Duplicate red tile: " + face.mjai());
      }
      used[kind][copy] = true;
      return kind * Tiles.COPIES + copy;
    }

    int first = kind == Tiles.M5 || kind == Tiles.P5 || kind == Tiles.S5 ? 1 : 0;
    for (int copy = first; copy < Tiles.COPIES; copy++) {
      if (!used[kind][copy]) {
        used[kind][copy] = true;
        return kind * Tiles.COPIES + copy;
      }
    }
    throw new IllegalStateException("No physical copy left for " + face.mjai());
  }

  private int ownPhysical(Face face) {
    int kind = face.kind();
    int first = face.red() ? Tiles.RED_COPY
        : (kind == Tiles.M5 || kind == Tiles.P5 || kind == Tiles.S5 ? 1 : 0);
    int last = face.red() ? Tiles.RED_COPY + 1 : Tiles.COPIES;

    for (int copy = first; copy < last; copy++) {
      int physical = kind * Tiles.COPIES + copy;
      if (table.view().holds(physical)) return physical;
    }
    throw new IllegalStateException("Own hand does not contain " + face.mjai());
  }

  private JsonObject recommend() throws Exception {
    Decisions decisions = table.decisions();
    int slot = decisions.slotOf(seat);
    if (slot < 0 || decisions.legalCount(slot) == 0) return none();

    loadPolicy();
    batch.clear();
    int index = writer.capture(table.view(), decisions, slot, batch);
    observation.bind(batch.words(), batch.start(index));

    Evaluation evaluation = policy.evaluate(observation);
    int best = evaluation.greedy();
    int actionCode = decisions.legal(slot, best);
    Action action = Action.of(actionCode);
    return format(action, evaluation.probabilities()[best]);
  }

  private void loadPolicy() throws Exception {
    if (policy != null) return;

    Path configPath = null;
    String configValue = System.getenv("AKAGI_BOT_CONFIG");
    if (configValue != null && !configValue.isBlank()) configPath = Path.of(configValue);

    String device = "cpu";
    if (configPath != null && Files.isRegularFile(configPath)) {
      JsonObject config = JsonParser.parseString(Files.readString(configPath)).getAsJsonObject();
      if (config.has("epsilon_model_4p_v4")) {
        String selected = config.get("epsilon_model_4p_v4").getAsString().trim().toLowerCase(Locale.ROOT);
        if (selected.equals("attack") || selected.equals("balance") || selected.equals("defence")) {
          modelName = selected;
        }
      }
      if (config.has("epsilon_device")) {
        String configuredDevice = config.get("epsilon_device").getAsString().trim();
        if (!configuredDevice.isEmpty()) device = configuredDevice;
      }
    }

    Path checkpoint = Path.of("models", "epsilon", "models", "4p-v4", modelName);
    if (!Files.isDirectory(checkpoint)) {
      throw new IllegalStateException("Missing Epsilon v4 checkpoint: " + checkpoint);
    }

    PolicyOptions options = new PolicyOptions(device, Precision.FLOAT32, 1, Kernels.EAGER);
    policy = ModelFamily.of(Series.PRISM).open(checkpoint, VARIANT, options);
    System.err.println("[epsilon-4p-v4] loaded Prism v4 " + modelName + " on " + device);
  }

  private JsonObject format(Action action, float probability) {
    String type = wireType(action.type());
    JsonObject response = new JsonObject();
    response.addProperty("type", type);

    JsonObject meta = new JsonObject();
    JsonObject show = new JsonObject();
    show.addProperty("title", "Epsilon-Prism v4 " + titleCase(modelName) + " - Top 1");

    JsonArray items = new JsonArray();
    JsonObject item = new JsonObject();
    item.addProperty("label", label(action));
    item.addProperty("value", String.format(Locale.ROOT, "%.1f%%", probability * 100.0));
    item.addProperty("prob", probability);
    item.addProperty("type", type);

    JsonArray tiles = tilesFor(action);
    if (!tiles.isEmpty()) item.add("pais", tiles);

    TurnEvent last = table.view().last();
    if (action.type() == Action.Type.CHI && last.tile() >= 0) {
      item.addProperty("pai", Face.of(last.tile(), last.red()).mjai());
    }
    if ((action.type() == Action.Type.CHI
        || action.type() == Action.Type.PON
        || action.type() == Action.Type.DAIMINKAN
        || action.type() == Action.Type.RON_AGARI)
        && last.seat() >= 0) {
      item.addProperty("target", last.seat());
      response.addProperty("target", last.seat());
    }

    items.add(item);
    show.add("items", items);
    meta.add("show", show);
    response.add("meta", meta);
    return response;
  }

  private JsonArray tilesFor(Action action) {
    JsonArray result = new JsonArray();
    TurnEvent last = table.view().last();
    boolean calledRed = last.red();
    int calledKind = last.tile();

    switch (action.type()) {
      case DAHAI, RIICHI_DAHAI ->
          result.add(Face.of(action.tile(), action.selection().red()).mjai());

      case CHI -> {
        for (int kind = action.base(); kind < action.base() + 3; kind++) {
          boolean red = kind == calledKind && calledRed;
          if (!red && kind != calledKind && action.selection().red()
              && isFive(kind)) red = true;
          result.add(Face.of(kind, red).mjai());
        }
      }

      case PON -> {
        int redCopies = (calledRed ? 1 : 0) + (action.selection().red() ? 1 : 0);
        for (int i = 0; i < 3; i++) result.add(Face.of(action.tile(), redCopies-- > 0).mjai());
      }

      case DAIMINKAN -> {
        int redCopies = (calledRed ? 1 : 0) + (holdsRed(action.tile()) ? 1 : 0);
        for (int i = 0; i < 4; i++) result.add(Face.of(action.tile(), redCopies-- > 0).mjai());
      }

      case ANKAN -> {
        boolean red = holdsRed(action.tile());
        for (int i = 0; i < 4; i++) result.add(Face.of(action.tile(), red && i == 0).mjai());
      }

      case KAKAN -> {
        Meld pon = null;
        for (int i = 0; i < table.view().meldCount(seat); i++) {
          Meld candidate = Meld.of(table.view().meld(seat, i));
          if (candidate.type() == Meld.Type.PON && candidate.base() == action.tile()) {
            pon = candidate;
            break;
          }
        }
        boolean oldRed = pon != null && pon.red();
        for (int i = 0; i < 3; i++) result.add(Face.of(action.tile(), oldRed && i == 0).mjai());
        result.add(Face.of(action.tile(), holdsRed(action.tile())).mjai());
      }

      case RON_AGARI -> {
        if (calledKind >= 0) result.add(Face.of(calledKind, calledRed).mjai());
      }

      default -> { }
    }
    return result;
  }

  private String label(Action action) {
    String tile = action.tile() >= 0
        ? Face.of(action.tile(), action.selection().red()).mjai() : "";
    return switch (action.type()) {
      case DAHAI -> "Discard " + tile;
      case RIICHI_DAHAI -> "Riichi - discard " + tile;
      case TSUMO_AGARI -> "Tsumo";
      case RON_AGARI -> "Ron";
      case CHI -> "Chi " + String.join(" ", jsonStrings(tilesFor(action)));
      case PON -> "Pon " + tile;
      case DAIMINKAN -> "Open kan " + String.join(" ", jsonStrings(tilesFor(action)));
      case ANKAN -> "Closed kan " + String.join(" ", jsonStrings(tilesFor(action)));
      case KAKAN -> "Added kan " + String.join(" ", jsonStrings(tilesFor(action)));
      case PASS -> "Pass";
      case KYUSHU_KYUHAI -> "Nine terminals";
      case NUKI -> "North extraction";
    };
  }

  private static List<String> jsonStrings(JsonArray array) {
    List<String> values = new ArrayList<>();
    for (JsonElement element : array) values.add(element.getAsString());
    return values;
  }

  private static String wireType(Action.Type type) {
    return switch (type) {
      case DAHAI -> "dahai";
      case RIICHI_DAHAI -> "reach_dahai";
      case TSUMO_AGARI -> "tsumo";
      case RON_AGARI -> "hora";
      case CHI -> "chi";
      case PON -> "pon";
      case DAIMINKAN -> "daiminkan";
      case ANKAN -> "ankan";
      case KAKAN -> "kakan";
      case PASS -> "none";
      case KYUSHU_KYUHAI -> "ryukyoku";
      case NUKI -> "nuki";
    };
  }

  private boolean holdsRed(int kind) {
    if (!isFive(kind)) return false;
    return table.view().holds(kind * Tiles.COPIES + Tiles.RED_COPY);
  }

  private static boolean isFive(int kind) {
    return kind == Tiles.M5 || kind == Tiles.P5 || kind == Tiles.S5;
  }

  private static String titleCase(String value) {
    return Character.toUpperCase(value.charAt(0)) + value.substring(1);
  }

  private static int integer(JsonObject object, String key, int fallback) {
    return object.has(key) && !object.get(key).isJsonNull()
        ? object.get(key).getAsInt() : fallback;
  }

  private static boolean bool(JsonObject object, String key, boolean fallback) {
    return object.has(key) && !object.get(key).isJsonNull()
        ? object.get(key).getAsBoolean() : fallback;
  }

  private static String string(JsonObject object, String key, String fallback) {
    return object.has(key) && !object.get(key).isJsonNull()
        ? object.get(key).getAsString() : fallback;
  }

  private static JsonObject none() {
    JsonObject response = new JsonObject();
    response.addProperty("type", "none");
    return response;
  }

  private void close() {
    if (policy != null) {
      try {
        policy.close();
      } catch (Exception failure) {
        System.err.println("[epsilon-4p-v4] close failed: " + failure);
      }
    }
  }
}
