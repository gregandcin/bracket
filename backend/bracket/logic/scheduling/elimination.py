from fastapi import HTTPException
from starlette import status

from bracket.models.db.match import Match, MatchCreateBody
from bracket.models.db.round import RoundInsertable
from bracket.models.db.tournament import Tournament
from bracket.models.db.util import RoundWithMatches, StageItemWithRounds
from bracket.sql.matches import sql_create_match
from bracket.sql.rounds import get_rounds_for_stage_item, sql_create_round
from bracket.sql.tournaments import sql_get_tournament
from bracket.utils.id_types import TournamentId
from tests.integration_tests.mocks import MOCK_NOW


def determine_matches_first_round(
    round_: RoundWithMatches, stage_item: StageItemWithRounds, tournament: Tournament
) -> list[MatchCreateBody]:
    suggestions: list[MatchCreateBody] = []

    for i in range(0, len(stage_item.inputs), 2):
        first_input = stage_item.inputs[i + 0]
        second_input = stage_item.inputs[i + 1]
        suggestions.append(
            MatchCreateBody(
                round_id=round_.id,
                court_id=None,
                stage_item_input1_id=first_input.id,
                stage_item_input1_winner_from_match_id=None,
                stage_item_input2_id=second_input.id,
                stage_item_input2_winner_from_match_id=None,
                duration_minutes=tournament.duration_minutes,
                margin_minutes=tournament.margin_minutes,
                custom_duration_minutes=None,
                custom_margin_minutes=None,
            )
        )

    return suggestions


def determine_matches_subsequent_round(
    prev_matches: list[Match],
    round_: RoundWithMatches,
    tournament: Tournament,
) -> list[MatchCreateBody]:
    suggestions: list[MatchCreateBody] = []

    for i in range(0, len(prev_matches), 2):
        first_match = prev_matches[i + 0]
        second_match = prev_matches[i + 1]

        suggestions.append(
            MatchCreateBody(
                round_id=round_.id,
                court_id=None,
                stage_item_input1_id=None,
                stage_item_input2_id=None,
                stage_item_input1_winner_from_match_id=first_match.id,
                stage_item_input2_winner_from_match_id=second_match.id,
                duration_minutes=tournament.duration_minutes,
                margin_minutes=tournament.margin_minutes,
                custom_duration_minutes=None,
                custom_margin_minutes=None,
            )
        )
    return suggestions


async def build_single_elimination_stage_item(
    tournament_id: TournamentId, stage_item: StageItemWithRounds
) -> None:
    rounds = await get_rounds_for_stage_item(tournament_id, stage_item.id)
    tournament = await sql_get_tournament(tournament_id)

    assert len(rounds) > 0
    first_round = rounds[0]

    prev_matches = [
        await sql_create_match(match)
        for match in determine_matches_first_round(first_round, stage_item, tournament)
    ]

    for round_ in rounds[1:]:
        prev_matches = [
            await sql_create_match(match)
            for match in determine_matches_subsequent_round(prev_matches, round_, tournament)
        ]


def get_number_of_rounds_to_create_single_elimination(team_count: int) -> int:
    if team_count < 1:
        return 0

    game_count_lookup = {
        2: 1,
        4: 2,
        8: 3,
        16: 4,
        32: 5,
    }
    if team_count not in game_count_lookup:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Number of teams invalid, should be one of {list(game_count_lookup.keys())}",
        )

    return game_count_lookup[team_count]


async def build_double_elimination_stage_item(
    tournament_id: TournamentId, stage_item: StageItemWithRounds
) -> None:
    """
    Build a 4-team double elimination bracket with the following structure:

    Rounds (created in this order so propagation via round.id works):
    - WB R01: 2 matches, inputs paired in order
    - LB R01: 1 match, losers of WB R01
    - WB R02: 1 match, winners of WB R01 (WB Final)
    - LB R02: 1 match, winner of LB R01 vs loser of WB R02 (LB Final)
    - GF: 1 match, winner of WB R02 vs winner of LB R02 (Grand Final)
    - GF Reset: 1 match, winner of GF vs loser of GF (only needed if LB wins GF)

    For now, support team_count == 4. Raise for others.
    """
    team_count = len(stage_item.inputs)
    if team_count != 4:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Double elimination currently supports only 4 teams",
        )

    tournament = await sql_get_tournament(tournament_id)

    # Create rounds explicitly with clear names
    wb_r1_id = await sql_create_round(
        RoundInsertable(created=MOCK_NOW, is_draft=False, stage_item_id=stage_item.id, name="WB R01")
    )
    lb_r1_id = await sql_create_round(
        RoundInsertable(created=MOCK_NOW, is_draft=False, stage_item_id=stage_item.id, name="LB R01")
    )
    wb_r2_id = await sql_create_round(
        RoundInsertable(created=MOCK_NOW, is_draft=False, stage_item_id=stage_item.id, name="WB R02")
    )
    lb_r2_id = await sql_create_round(
        RoundInsertable(created=MOCK_NOW, is_draft=False, stage_item_id=stage_item.id, name="LB R02")
    )
    gf_id = await sql_create_round(
        RoundInsertable(created=MOCK_NOW, is_draft=False, stage_item_id=stage_item.id, name="GF")
    )
    gf_reset_id = await sql_create_round(
        RoundInsertable(created=MOCK_NOW, is_draft=False, stage_item_id=stage_item.id, name="GF Reset")
    )

    # WB R01: inputs paired like single elimination first round
    inputs = stage_item.inputs
    assert len(inputs) == 4

    wb_r1_m1 = await sql_create_match(
        MatchCreateBody(
            round_id=wb_r1_id,
            court_id=None,
            stage_item_input1_id=inputs[0].id,
            stage_item_input2_id=inputs[1].id,
            stage_item_input1_winner_from_match_id=None,
            stage_item_input2_winner_from_match_id=None,
            stage_item_input1_loser_from_match_id=None,
            stage_item_input2_loser_from_match_id=None,
            duration_minutes=tournament.duration_minutes,
            margin_minutes=tournament.margin_minutes,
            custom_duration_minutes=None,
            custom_margin_minutes=None,
        )
    )
    wb_r1_m2 = await sql_create_match(
        MatchCreateBody(
            round_id=wb_r1_id,
            court_id=None,
            stage_item_input1_id=inputs[2].id,
            stage_item_input2_id=inputs[3].id,
            stage_item_input1_winner_from_match_id=None,
            stage_item_input2_winner_from_match_id=None,
            stage_item_input1_loser_from_match_id=None,
            stage_item_input2_loser_from_match_id=None,
            duration_minutes=tournament.duration_minutes,
            margin_minutes=tournament.margin_minutes,
            custom_duration_minutes=None,
            custom_margin_minutes=None,
        )
    )

    # LB R01: losers from WB R01 matches
    lb_r1_m1 = await sql_create_match(
        MatchCreateBody(
            round_id=lb_r1_id,
            court_id=None,
            stage_item_input1_id=None,
            stage_item_input2_id=None,
            stage_item_input1_winner_from_match_id=None,
            stage_item_input2_winner_from_match_id=None,
            stage_item_input1_loser_from_match_id=wb_r1_m1.id,
            stage_item_input2_loser_from_match_id=wb_r1_m2.id,
            duration_minutes=tournament.duration_minutes,
            margin_minutes=tournament.margin_minutes,
            custom_duration_minutes=None,
            custom_margin_minutes=None,
        )
    )

    # WB R02: winners of WB R01 matches
    wb_r2_m1 = await sql_create_match(
        MatchCreateBody(
            round_id=wb_r2_id,
            court_id=None,
            stage_item_input1_id=None,
            stage_item_input2_id=None,
            stage_item_input1_winner_from_match_id=wb_r1_m1.id,
            stage_item_input2_winner_from_match_id=wb_r1_m2.id,
            stage_item_input1_loser_from_match_id=None,
            stage_item_input2_loser_from_match_id=None,
            duration_minutes=tournament.duration_minutes,
            margin_minutes=tournament.margin_minutes,
            custom_duration_minutes=None,
            custom_margin_minutes=None,
        )
    )

    # LB R02: winner of LB R01 vs loser of WB R02
    lb_r2_m1 = await sql_create_match(
        MatchCreateBody(
            round_id=lb_r2_id,
            court_id=None,
            stage_item_input1_id=None,
            stage_item_input2_id=None,
            stage_item_input1_winner_from_match_id=lb_r1_m1.id,
            stage_item_input2_winner_from_match_id=None,
            stage_item_input1_loser_from_match_id=None,
            stage_item_input2_loser_from_match_id=wb_r2_m1.id,
            duration_minutes=tournament.duration_minutes,
            margin_minutes=tournament.margin_minutes,
            custom_duration_minutes=None,
            custom_margin_minutes=None,
        )
    )

    # GF: winner WB R02 vs winner LB R02
    gf_m1 = await sql_create_match(
        MatchCreateBody(
            round_id=gf_id,
            court_id=None,
            stage_item_input1_id=None,
            stage_item_input2_id=None,
            stage_item_input1_winner_from_match_id=wb_r2_m1.id,
            stage_item_input2_winner_from_match_id=lb_r2_m1.id,
            stage_item_input1_loser_from_match_id=None,
            stage_item_input2_loser_from_match_id=None,
            duration_minutes=tournament.duration_minutes,
            margin_minutes=tournament.margin_minutes,
            custom_duration_minutes=None,
            custom_margin_minutes=None,
        )
    )

    # GF Reset: winner GF vs loser GF (only needed if LB wins GF)
    await sql_create_match(
        MatchCreateBody(
            round_id=gf_reset_id,
            court_id=None,
            stage_item_input1_id=None,
            stage_item_input2_id=None,
            stage_item_input1_winner_from_match_id=gf_m1.id,
            stage_item_input2_winner_from_match_id=None,
            stage_item_input1_loser_from_match_id=None,
            stage_item_input2_loser_from_match_id=gf_m1.id,
            duration_minutes=tournament.duration_minutes,
            margin_minutes=tournament.margin_minutes,
            custom_duration_minutes=None,
            custom_margin_minutes=None,
        )
    )
