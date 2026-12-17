package org.batfish.minesweeper.smt;

import static org.batfish.minesweeper.smt.Encoder.OUTPUT_DIRECTORY_PROPERTY;
import static org.hamcrest.MatcherAssert.assertThat;
import static org.hamcrest.Matchers.equalTo;
import static org.hamcrest.Matchers.instanceOf;

import com.google.common.collect.ImmutableSortedMap;
import com.microsoft.z3.Context;
import com.microsoft.z3.Solver;
import com.microsoft.z3.Status;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;
import java.util.Set;
import org.batfish.common.Answerer;
import org.batfish.datamodel.IpWildcard;
import org.batfish.datamodel.answers.AnswerElement;
import org.batfish.main.Batfish;
import org.batfish.main.BatfishTestUtils;
import org.batfish.main.TestrigText;
import org.batfish.minesweeper.answers.SmtReachabilityAnswerElement;
import org.batfish.minesweeper.question.SmtReachabilityQuestionPlugin.ReachabilityQuestion;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;

/**
 * Independent Z3 verification framework for Phase 1 IS-IS SMT encoding correctness.
 *
 * <p>Every test verifies both:
 *
 * <ol>
 *   <li>the base SMT encoding (with scenario assumptions) is {@code SATISFIABLE} (no accidental
 *       contradiction), and
 *   <li>the negation of the expected SPF / forwarding / route-selection outcome is {@code
 *       UNSATISFIABLE} (the encoding uniquely forces the exact expected semantics).
 * </ol>
 */
public final class IsisSpfSmtVerificationTest {

  @Rule public TemporaryFolder _temp = new TemporaryFolder();

  private String emitBaseSmt(
      String folderName,
      Map<String, String> configs,
      String ingress,
      String finalNode,
      String dstPrefix,
      int maxFailures)
      throws Exception {
    ImmutableSortedMap.Builder<String, byte[]> bytes = ImmutableSortedMap.naturalOrder();
    configs.forEach((name, content) -> bytes.put(name, content.getBytes(StandardCharsets.UTF_8)));
    TestrigText testrig = TestrigText.builder().setConfigurationBytes(bytes.build()).build();
    Batfish batfish = BatfishTestUtils.getBatfishFromTestrigText(testrig, _temp);
    batfish.computeDataPlane(batfish.getSnapshot());

    Path output = _temp.newFolder(folderName).toPath();
    System.setProperty(OUTPUT_DIRECTORY_PROPERTY, output.toString());
    try {
      ReachabilityQuestion question = new ReachabilityQuestion();
      question.setIngressNodeRegex(ingress);
      question.setFinalNodeRegex(finalNode);
      question.setDstIps(Set.of(IpWildcard.parse(dstPrefix)));
      question.setFailures(maxFailures);
      AnswerElement answer = Answerer.create(question, batfish).answer(batfish.getSnapshot());
      assertThat(answer, instanceOf(SmtReachabilityAnswerElement.class));
    } finally {
      System.clearProperty(OUTPUT_DIRECTORY_PROPERTY);
    }

    String raw =
        new String(Files.readAllBytes(output.resolve("smt_encoding.smt2")), StandardCharsets.UTF_8);
    StringBuilder base = new StringBuilder();
    for (String line : raw.split("\n")) {
      String trimmed = line.trim();
      if (trimmed.equals("(check-sat)")
          || trimmed.equals("(get-model)")
          || trimmed.equals(";(get-model)")
          || trimmed.contains("reachable_" + ingress)) {
        continue;
      }
      base.append(line).append('\n');
    }
    return base.toString();
  }

  private static void assertEntails(String label, String smt, String scenarioAssumptions, String expected) {
    try (Context ctx = new Context()) {
      String scenarioSmt = smt + "\n" + scenarioAssumptions + "\n";
      Solver satCheck = ctx.mkSolver();
      satCheck.add(ctx.parseSMTLIB2String(scenarioSmt, null, null, null, null));
      Status satStatus = satCheck.check();
      assertThat(label + " must be SAT under scenario assumptions", satStatus, equalTo(Status.SATISFIABLE));

      Solver entailCheck = ctx.mkSolver();
      entailCheck.add(
          ctx.parseSMTLIB2String(
              scenarioSmt + "(assert (not " + expected + "))\n", null, null, null, null));
      Status entailStatus = entailCheck.check();
      assertThat(
          label
              + " failed entailment; counterexample model:\n"
              + (entailStatus == Status.SATISFIABLE ? entailCheck.getModel() : ""),
          entailStatus,
          equalTo(Status.UNSATISFIABLE));
    }
  }

  private static Map<String, String> diamondTopology(int costSA, int costAD, int costSB, int costBD) {
    String cfgS =
        "hostname S\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.1.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric " + costSA + "\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.2.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric " + costSB + "\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0001.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n!\n";
    String cfgA =
        "hostname A\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.1.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric " + costSA + "\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.3.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric " + costAD + "\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0002.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n!\n";
    String cfgB =
        "hostname B\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.2.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric " + costSB + "\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.4.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric " + costBD + "\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0003.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n!\n";
    String cfgD =
        "hostname D\n!\n"
            + "interface Loopback0\n"
            + " ip address 5.5.5.5 255.255.255.255\n"
            + " ip router isis 1\n"
            + " isis passive\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.3.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric " + costAD + "\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.4.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric " + costBD + "\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0004.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n!\n";
    return Map.of("S.cfg", cfgS, "A.cfg", cfgA, "B.cfg", cfgB, "D.cfg", cfgD);
  }

  @Test
  public void testShortestPathAndEcmp() throws Exception {
    String base = emitBaseSmt("isis-ecmp", diamondTopology(10, 10, 10, 10), "s", "d", "5.5.5.5/32", 0);
    assertEntails(
        "Equal-cost diamond yields exact ECMP at s with distance 20",
        base,
        "",
        "(and |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_reachable|"
            + " (= |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_distance| 20)"
            + " |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_ecmp_GigabitEthernet0_0|"
            + " |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_ecmp_GigabitEthernet0_1|"
            + " |0_ISIS-SPF_ISIS_L2_a_5_5_5_5_32_ecmp_GigabitEthernet0_1|"
            + " (not |0_ISIS-SPF_ISIS_L2_a_5_5_5_5_32_ecmp_GigabitEthernet0_0|)"
            + " |0_ISIS-SPF_ISIS_L2_b_5_5_5_5_32_ecmp_GigabitEthernet0_1|"
            + " (not |0_ISIS-SPF_ISIS_L2_b_5_5_5_5_32_ecmp_GigabitEthernet0_0|))");
  }

  @Test
  public void testLinkFailureSpfRecomputation() throws Exception {
    String base = emitBaseSmt("isis-fail", diamondTopology(10, 10, 10, 30), "s", "d", "5.5.5.5/32", 2);
    // No failure: s -> a -> d (cost 20).
    assertEntails(
        "All links up uses s->a->d",
        base,
        "(assert (= |0_FAILED-EDGE_a_s| 0))\n"
            + "(assert (= |0_FAILED-EDGE_a_d| 0))\n"
            + "(assert (= |0_FAILED-EDGE_b_s| 0))\n"
            + "(assert (= |0_FAILED-EDGE_b_d| 0))\n",
        "(and (= |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_distance| 20)"
            + " |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_ecmp_GigabitEthernet0_0|"
            + " (not |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_ecmp_GigabitEthernet0_1|))");

    // Link a-d fails: s switches to b (cost 40), and a reroutes back via s->b->d (cost 50).
    assertEntails(
        "Link a-d failure reconverges s->b->d and a->s->b->d",
        base,
        "(assert (= |0_FAILED-EDGE_a_s| 0))\n"
            + "(assert (= |0_FAILED-EDGE_a_d| 1))\n"
            + "(assert (= |0_FAILED-EDGE_b_s| 0))\n"
            + "(assert (= |0_FAILED-EDGE_b_d| 0))\n",
        "(and (= |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_distance| 40)"
            + " (not |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_ecmp_GigabitEthernet0_0|)"
            + " |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_ecmp_GigabitEthernet0_1|"
            + " (= |0_ISIS-SPF_ISIS_L2_a_5_5_5_5_32_distance| 50)"
            + " |0_ISIS-SPF_ISIS_L2_a_5_5_5_5_32_ecmp_GigabitEthernet0_0|"
            + " (not |0_ISIS-SPF_ISIS_L2_a_5_5_5_5_32_ecmp_GigabitEthernet0_1|))");

    // Both uplinks of s fail: s becomes unreachable.
    assertEntails(
        "Both uplinks of s failed makes s unreachable",
        base,
        "(assert (= |0_FAILED-EDGE_a_s| 1))\n"
            + "(assert (= |0_FAILED-EDGE_b_s| 1))\n"
            + "(assert (= |0_FAILED-EDGE_a_d| 0))\n"
            + "(assert (= |0_FAILED-EDGE_b_d| 0))\n",
        "(not |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_reachable|)");
  }

  @Test
  public void testSymbolicCostChangeFlipsRoutingAndCreatesEcmp() throws Exception {
    String base = emitBaseSmt("isis-cost", diamondTopology(10, 10, 10, 30), "s", "d", "5.5.5.5/32", 0);
    String unpinned =
        base.replace("(assert (= Config_s_Interface_GigabitEthernet0_0_Isis_L2_cost 10))", "");

    // Raising s->a cost to 30 ties s->a->d (40) with s->b->d (40) -> ECMP.
    assertEntails(
        "Cost 30 creates ECMP at s",
        unpinned,
        "(assert (= Config_s_Interface_GigabitEthernet0_0_Isis_L2_cost 30))\n",
        "(and (= |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_distance| 40)"
            + " |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_ecmp_GigabitEthernet0_0|"
            + " |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_ecmp_GigabitEthernet0_1|)");

    // Raising s->a cost to 50 flips s exclusively to b.
    assertEntails(
        "Cost 50 flips s to b only",
        unpinned,
        "(assert (= Config_s_Interface_GigabitEthernet0_0_Isis_L2_cost 50))\n",
        "(and (= |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_distance| 40)"
            + " (not |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_ecmp_GigabitEthernet0_0|)"
            + " |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_ecmp_GigabitEthernet0_1|)");
  }

  @Test
  public void testWideMetricExceedingLegacy65536Cap() throws Exception {
    String base =
        emitBaseSmt(
            "isis-wide-metric",
            diamondTopology(100_000, 100_000, 150_000, 150_000),
            "s",
            "d",
            "5.5.5.5/32",
            0);
    assertEntails(
        "Wide-metric distance 200000 is representable in ISIS-SPF and OVERALL_BEST",
        base,
        "",
        "(and |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_reachable|"
            + " (= |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_distance| 200000)"
            + " (= |0_s_OVERALL_BEST_None_metric| 200000)"
            + " |0_CONTROL-FORWARDING_s_GigabitEthernet0/0|"
            + " (not |0_CONTROL-FORWARDING_s_GigabitEthernet0/1|))");
  }

  @Test
  public void testZeroCostLinkIsCycleFreeAndSatisfiable() throws Exception {
    // s --(0)-- a --(10)-- d, with b --(0)-- a.
    // Both s and b reach d via a with distance 10, while a never loops back to s or b.
    String cfgS =
        "hostname S\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.1.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 0\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0001.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n!\n";
    String cfgA =
        "hostname A\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.1.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 0\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.2.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n!\n"
            + "interface GigabitEthernet0/2\n"
            + " ip address 10.0.3.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 0\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0002.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n!\n";
    String cfgB =
        "hostname B\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.3.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 0\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0003.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n!\n";
    String cfgD =
        "hostname D\n!\n"
            + "interface Loopback0\n"
            + " ip address 5.5.5.5 255.255.255.255\n"
            + " ip router isis 1\n"
            + " isis passive\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.2.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0004.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n!\n";

    String base =
        emitBaseSmt(
            "isis-zero-cost",
            Map.of("S.cfg", cfgS, "A.cfg", cfgA, "B.cfg", cfgB, "D.cfg", cfgD),
            "s",
            "d",
            "5.5.5.5/32",
            0);
    // Explicitly test with 0-cost pinned on both ends of s-a and b-a (unpinning parser defaults if any).
    String zeroPinned =
        base.replaceAll(
                "\\(assert \\(= Config_(s|b)_Interface_GigabitEthernet0_0_Isis_L2_cost \\d+\\)\\)",
                "(assert (= Config_$1_Interface_GigabitEthernet0_0_Isis_L2_cost 0))")
            .replaceAll(
                "\\(assert \\(= Config_a_Interface_GigabitEthernet0_(0|2)_Isis_L2_cost \\d+\\)\\)",
                "(assert (= Config_a_Interface_GigabitEthernet0_$1_Isis_L2_cost 0))");
    assertEntails(
        "Bidirectional zero-cost links are cycle-free and SAT",
        zeroPinned,
        "",
        "(and (= |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_distance| 10)"
            + " (= |0_ISIS-SPF_ISIS_L2_a_5_5_5_5_32_distance| 10)"
            + " (= |0_ISIS-SPF_ISIS_L2_b_5_5_5_5_32_distance| 10)"
            + " |0_ISIS-SPF_ISIS_L2_s_5_5_5_5_32_ecmp_GigabitEthernet0_0|"
            + " |0_ISIS-SPF_ISIS_L2_b_5_5_5_5_32_ecmp_GigabitEthernet0_0|"
            + " |0_ISIS-SPF_ISIS_L2_a_5_5_5_5_32_ecmp_GigabitEthernet0_1|"
            + " (not |0_ISIS-SPF_ISIS_L2_a_5_5_5_5_32_ecmp_GigabitEthernet0_0|)"
            + " (not |0_ISIS-SPF_ISIS_L2_a_5_5_5_5_32_ecmp_GigabitEthernet0_2|))");
  }

  @Test
  public void testL1L2LeakingAndLevelPreference() throws Exception {
    // r1 (Area 49.0001, L1-only) --15-- r2 (Area 49.0001, L1/L2) --25-- r3 (Area 49.0002, L2-only).
    // r1 originates 1.1.1.1/32 into L1 -> r2 leaks into L2 -> r3 learns 1.1.1.1/32 with metric 40.
    // r3 originates 3.3.3.3/32 into L2 -> r1 reaches it via L1 attached default 0.0.0.0/0 from r2.
    String cfgR1 =
        "hostname R1\n!\n"
            + "interface Loopback0\n"
            + " ip address 1.1.1.1 255.255.255.255\n"
            + " ip router isis 1\n"
            + " isis passive\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.1.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis circuit-type level-1\n"
            + " isis network point-to-point\n"
            + " isis metric 15 level-1\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0001.00\n"
            + " is-type level-1\n"
            + " metric-style wide\n!\n";
    String cfgR2 =
        "hostname R2\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.1.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis circuit-type level-1\n"
            + " isis network point-to-point\n"
            + " isis metric 15 level-1\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.2.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis circuit-type level-2-only\n"
            + " isis network point-to-point\n"
            + " isis metric 25 level-2\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0002.00\n"
            + " metric-style wide\n!\n";
    String cfgR3 =
        "hostname R3\n!\n"
            + "interface Loopback0\n"
            + " ip address 3.3.3.3 255.255.255.255\n"
            + " ip router isis 1\n"
            + " isis passive\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.2.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis circuit-type level-2-only\n"
            + " isis network point-to-point\n"
            + " isis metric 25 level-2\n!\n"
            + "router isis 1\n"
            + " net 49.0002.0000.0000.0003.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n!\n";

    Map<String, String> configs = Map.of("R1.cfg", cfgR1, "R2.cfg", cfgR2, "R3.cfg", cfgR3);

    // 1. L1 -> L2 leaking: r3 reaches r1's 1.1.1.1/32 via r2 with distance 15 + 25 = 40.
    String toR1 = emitBaseSmt("isis-l1-to-l2", configs, "r3", "r1", "1.1.1.1/32", 0);
    assertEntails(
        "L1 route 1.1.1.1/32 leaks into L2 at r2 and reaches r3 with distance 40",
        toR1,
        "",
        "(and |0_ISIS-SPF_ISIS_L2_r3_1_1_1_1_32_reachable|"
            + " (= |0_ISIS-SPF_ISIS_L2_r3_1_1_1_1_32_distance| 40)"
            + " |0_ISIS-SPF_ISIS_L2_r3_1_1_1_1_32_ecmp_GigabitEthernet0_0|"
            + " |0_CONTROL-FORWARDING_r3_GigabitEthernet0/0|"
            + " |0_CONTROL-FORWARDING_r2_GigabitEthernet0/0|)");

    // 2. Attached default: r1 (L1-only) reaches r3's 3.3.3.3/32 via 0.0.0.0/0 originated by r2.
    String toR3 = emitBaseSmt("isis-l1-default", configs, "r1", "r3", "3.3.3.3/32", 0);
    assertEntails(
        "L1-only r1 reaches L2 prefix 3.3.3.3/32 via attached default from r2",
        toR3,
        "",
        "(and |0_ISIS-SPF_ISIS_L1_r1_0_0_0_0_0_reachable|"
            + " (= |0_ISIS-SPF_ISIS_L1_r1_0_0_0_0_0_distance| 15)"
            + " |0_CONTROL-FORWARDING_r1_GigabitEthernet0/0|"
            + " |0_CONTROL-FORWARDING_r2_GigabitEthernet0/1|)");
  }

  @Test
  public void testL1StrictlyPreferredOverL2EvenWithHigherMetric() throws Exception {
    // r1 (Area 49.0001, L1/L2) --(50)-- r2 (Area 49.0001, L1/L2, Loopback0 5.5.5.5/32)
    // r1 (Area 49.0001, L1/L2) --(5)-- r3 (Area 49.0002, L2-only) --(5)-- r2
    // So at r1: L1 distance to 5.5.5.5/32 is 50 (via Gi0/0 -> r2), while L2 distance is 10
    // (via Gi0/1 -> r3 -> r2). IS-IS must still strictly prefer L1 (Gi0/0, metric 50).
    String cfgR1 =
        "hostname R1\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.1.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 50\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.2.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 5\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0001.00\n"
            + " metric-style wide\n!\n";
    String cfgR2 =
        "hostname R2\n!\n"
            + "interface Loopback0\n"
            + " ip address 5.5.5.5 255.255.255.255\n"
            + " ip router isis 1\n"
            + " isis passive\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.1.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 50\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.3.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 5\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0002.00\n"
            + " metric-style wide\n!\n";
    String cfgR3 =
        "hostname R3\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.2.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 5\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.3.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 5\n!\n"
            + "router isis 1\n"
            + " net 49.0002.0000.0000.0003.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n!\n";

    String base =
        emitBaseSmt(
            "isis-l1-pref",
            Map.of("R1.cfg", cfgR1, "R2.cfg", cfgR2, "R3.cfg", cfgR3),
            "r1",
            "r2",
            "5.5.5.5/32",
            0);
    assertEntails(
        "L1 (cost 50, Gi0/0) strictly preferred over L2 (cost 10, Gi0/1)",
        base,
        "",
        "(and (= |0_ISIS-SPF_ISIS_L1_r1_5_5_5_5_32_distance| 50)"
            + " (= |0_ISIS-SPF_ISIS_L2_r1_5_5_5_5_32_distance| 10)"
            + " (= |0_r1_OVERALL_BEST_None_metric| 50)"
            + " |0_CONTROL-FORWARDING_r1_GigabitEthernet0/0|"
            + " (not |0_CONTROL-FORWARDING_r1_GigabitEthernet0/1|))");
  }

  @Test
  public void testIsisAndBgpOverallSelection() throws Exception {
    // r1 --(eBGP AD 20)--> r3 (5.5.5.5/32)
    // r1 --(IS-IS L2 AD 115)--> r2 --(IS-IS L2)--> r3 (5.5.5.5/32)
    String cfgR1 =
        "hostname R1\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.13.1 255.255.255.252\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.12.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0001.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n!\n"
            + "router bgp 65001\n"
            + " neighbor 10.0.13.2 remote-as 65003\n!\n";
    String cfgR2 =
        "hostname R2\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.12.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.23.1 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0002.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n!\n";
    String cfgR3 =
        "hostname R3\n!\n"
            + "interface Loopback0\n"
            + " ip address 5.5.5.5 255.255.255.255\n"
            + " ip router isis 1\n"
            + " isis passive\n!\n"
            + "interface GigabitEthernet0/0\n"
            + " ip address 10.0.13.2 255.255.255.252\n!\n"
            + "interface GigabitEthernet0/1\n"
            + " ip address 10.0.23.2 255.255.255.252\n"
            + " ip router isis 1\n"
            + " isis network point-to-point\n"
            + " isis metric 10\n!\n"
            + "router isis 1\n"
            + " net 49.0001.0000.0000.0003.00\n"
            + " is-type level-2-only\n"
            + " metric-style wide\n!\n"
            + "router bgp 65003\n"
            + " network 5.5.5.5 mask 255.255.255.255\n"
            + " neighbor 10.0.13.1 remote-as 65001\n!\n";

    String base =
        emitBaseSmt(
            "isis-bgp-ad",
            Map.of("R1.cfg", cfgR1, "R2.cfg", cfgR2, "R3.cfg", cfgR3),
            "r1",
            "r3",
            "5.5.5.5/32",
            1);

    // All links up: eBGP (AD 20) beats IS-IS L2 (AD 115), so r1 forwards via Gi0/0 (to r3).
    assertEntails(
        "eBGP (AD 20) beats IS-IS L2 (AD 115) when r1-r3 is up",
        base,
        "(assert (= |0_FAILED-EDGE_r1_r3| 0))\n"
            + "(assert (= |0_FAILED-EDGE_r1_r2| 0))\n"
            + "(assert (= |0_FAILED-EDGE_r2_r3| 0))\n",
        "(and (= |0_r1_OVERALL_BEST_None_adminDist| 20)"
            + " |0_CONTROL-FORWARDING_r1_GigabitEthernet0/0|"
            + " (not |0_CONTROL-FORWARDING_r1_GigabitEthernet0/1|))");

    // Link r1-r3 fails: r1 falls back to IS-IS L2 (AD 115) via Gi0/1 (to r2).
    assertEntails(
        "r1 falls back to IS-IS L2 (AD 115) when eBGP link r1-r3 fails",
        base,
        "(assert (= |0_FAILED-EDGE_r1_r3| 1))\n"
            + "(assert (= |0_FAILED-EDGE_r1_r2| 0))\n"
            + "(assert (= |0_FAILED-EDGE_r2_r3| 0))\n",
        "(and (= |0_r1_OVERALL_BEST_None_adminDist| 115)"
            + " (not |0_CONTROL-FORWARDING_r1_GigabitEthernet0/0|)"
            + " |0_CONTROL-FORWARDING_r1_GigabitEthernet0/1|)");
  }
}
